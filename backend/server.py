import asyncio
import json
import re
import time
from fastapi import FastAPI, APIRouter, HTTPException, Depends, Request
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
import os
import logging
from pathlib import Path
from pydantic import BaseModel
from typing import List, Optional, Any
import uuid
import base64
from io import BytesIO
from PIL import Image
from datetime import datetime, timezone, timedelta
import bcrypt
import jwt
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import DuplicateKeyError
from fastapi import UploadFile, File

# Google Gemini SDK — the ONLY AI provider (billed to the owner's own
# Google AI Studio key in GEMINI_API_KEY).
try:
    from google import genai as _genai
    from google.genai import types as _genai_types
    _GENAI_AVAILABLE = True
except Exception:  # pragma: no cover
    _GENAI_AVAILABLE = False

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# Model ids — override in Vercel env without a code change if Google renames them.
HERO_MODEL = (os.environ.get("HERO_MODEL") or "gemini-3-pro-image-preview").strip()
EDIT_MODEL = (os.environ.get("EDIT_MODEL") or "gemini-3.1-flash-image").strip()
# "1K" or "2K" — same Google price; 2K is sharper but slower and bigger to store.
RENDER_IMAGE_SIZE = (os.environ.get("RENDER_IMAGE_SIZE") or "1K").strip().upper()

app = FastAPI()
api_router = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# MongoDB
# ---------------------------------------------------------------------------
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "hedaply")
mongo_client = AsyncIOMotorClient(MONGO_URL, tz_aware=True, tzinfo=timezone.utc)
db = mongo_client[DB_NAME]

try:
    RENDER_TTL_DAYS = int(os.environ.get("RENDER_TTL_DAYS", "30"))
except ValueError:
    RENDER_TTL_DAYS = 30
RENDER_TTL_SECONDS = max(1, RENDER_TTL_DAYS) * 24 * 60 * 60  # default 30 days

# Rolling-24h render caps. 0 or less = unlimited (mid-competition escape hatch).
try:
    RENDER_CAP_PER_USER_24H = int(os.environ.get("RENDER_CAP_PER_USER_24H", "20"))
except ValueError:
    RENDER_CAP_PER_USER_24H = 20
try:
    RENDER_CAP_GLOBAL_24H = int(os.environ.get("RENDER_CAP_GLOBAL_24H", "150"))
except ValueError:
    RENDER_CAP_GLOBAL_24H = 150

# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------
JWT_ALGORITHM = "HS256"
JWT_TOKEN_DAYS = 30  # long-lived for kiosk + iPads

def get_jwt_secret() -> str:
    return os.environ["JWT_SECRET"]

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))

def create_user_token(user_id: str, email: str, role: str, jti: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "jti": jti,
        "exp": datetime.now(timezone.utc) + timedelta(days=JWT_TOKEN_DAYS),
        "type": "user",
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)


def parse_device_label(ua: str) -> dict:
    """Best-effort device label from a User-Agent string. No external deps."""
    ua = ua or ""
    s = ua.lower()
    # OS
    if "windows" in s:
        os_name = "Windows"
    elif "iphone" in s or "ipad" in s or " ios " in s or "; cpu os " in s:
        os_name = "iPad" if "ipad" in s else "iPhone"
    elif "mac os x" in s or "macintosh" in s:
        os_name = "macOS"
    elif "android" in s:
        os_name = "Android"
    elif "linux" in s:
        os_name = "Linux"
    elif "smart-tv" in s or "tv" in s and "android" in s:
        os_name = "Smart TV"
    else:
        os_name = "Unknown"
    # Browser (order matters)
    if "edg/" in s:
        browser = "Edge"
    elif "samsungbrowser" in s:
        browser = "Samsung Internet"
    elif "fxios" in s or "firefox" in s:
        browser = "Firefox"
    elif "opr/" in s or "opera" in s:
        browser = "Opera"
    elif "chrome/" in s and "edg/" not in s:
        browser = "Chrome"
    elif "safari/" in s and "chrome/" not in s:
        browser = "Safari"
    else:
        browser = "Browser"
    # Device kind
    if "mobile" in s and os_name != "iPad":
        kind = "Mobile"
    elif "ipad" in s or "tablet" in s:
        kind = "Tablet"
    elif os_name in ("Smart TV",):
        kind = "TV"
    else:
        kind = "Desktop"
    return {"label": f"{browser} on {os_name}", "kind": kind, "os": os_name, "browser": browser}


async def get_current_user(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = auth[7:]
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = await db.users.find_one({"_id": payload.get("sub")})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    # Sessions are mandatory — any token without a session id (older or revoked)
    # forces a re-login. This guarantees every active login is visible in /sessions.
    jti = payload.get("jti")
    if not jti:
        raise HTTPException(status_code=401, detail="Please sign in again")
    session = await db.sessions.find_one({"_id": jti})
    if not session:
        raise HTTPException(status_code=401, detail="Session revoked")

    # bump last_seen at most every 2 minutes
    last = session.get("last_seen_at")
    if last and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if not last or (now - last).total_seconds() > 120:
        await db.sessions.update_one({"_id": jti}, {"$set": {"last_seen_at": now}})

    return {
        "id": user["_id"],
        "email": user["email"],
        "name": user.get("name") or user["email"],
        "role": user.get("role", "staff"),
        "jti": jti,
    }


async def require_owner(user: dict = Depends(get_current_user)) -> dict:
    if user["role"] != "owner":
        raise HTTPException(status_code=403, detail="Owner access required")
    return user

# Watermark logo — bundled locally at backend/assets/watermark.png so we
# never depend on the Emergent CDN at runtime.
watermark_logo_cache = None
WATERMARK_LOGO_PATH = Path(__file__).parent / "assets" / "watermark.png"

def load_watermark_logo():
    global watermark_logo_cache
    try:
        with Image.open(WATERMARK_LOGO_PATH) as im:
            watermark_logo_cache = im.convert("RGBA")
        logger.info(f"Watermark logo loaded: {watermark_logo_cache.size}")
        return True
    except Exception as e:
        logger.error(f"Watermark load failed from {WATERMARK_LOGO_PATH}: {e}")
        return False

# Load at startup
load_watermark_logo()

def enforce_16_9(image_base64: str) -> str:
    """Crop or pad the generated image to exact 16:9 landscape, then re-encode."""
    try:
        img_bytes = base64.b64decode(image_base64)
        im = Image.open(BytesIO(img_bytes)).convert("RGB")
        w, h = im.size
        target = 16 / 9
        current = w / h
        if abs(current - target) < 0.01:
            return image_base64  # already 16:9
        if current > target:
            # too wide → crop sides
            new_w = int(h * target)
            left = (w - new_w) // 2
            im = im.crop((left, 0, left + new_w, h))
        else:
            # too tall → crop top/bottom
            new_h = int(w / target)
            top = (h - new_h) // 2
            im = im.crop((0, top, w, top + new_h))
        out = BytesIO()
        im.save(out, format="JPEG", quality=95)
        out.seek(0)
        return base64.b64encode(out.read()).decode("utf-8")
    except Exception as e:
        logger.error(f"16:9 enforce error: {e}")
        return image_base64


def enforce_aspect(image_base64: str, target_aspect: float) -> str:
    """Crop the generated image to a specific target aspect (w/h).
    Used for site-image renders so the output matches the customer's photo
    proportions regardless of what Gemini returned."""
    try:
        img_bytes = base64.b64decode(image_base64)
        im = Image.open(BytesIO(img_bytes)).convert("RGB")
        w, h = im.size
        current = w / h
        if abs(current - target_aspect) < 0.01:
            return image_base64  # already matches
        if current > target_aspect:
            new_w = int(h * target_aspect)
            left = (w - new_w) // 2
            im = im.crop((left, 0, left + new_w, h))
        else:
            new_h = int(w / target_aspect)
            top = (h - new_h) // 2
            im = im.crop((0, top, w, top + new_h))
        out = BytesIO()
        im.save(out, format="JPEG", quality=95)
        out.seek(0)
        return base64.b64encode(out.read()).decode("utf-8")
    except Exception as e:
        logger.error(f"aspect enforce error: {e}")
        return image_base64


def _to_jpeg(image_base64: str) -> str:
    try:
        im = Image.open(BytesIO(base64.b64decode(image_base64))).convert("RGB")
        out = BytesIO()
        im.save(out, format="JPEG", quality=92)
        return base64.b64encode(out.getvalue()).decode("utf-8")
    except Exception as e:  # noqa: BLE001
        logger.error(f"jpeg convert error: {e}")
        return image_base64


_PIN_COLORS = {
    "A": (180, 145, 74),   # gold
    "B": (107, 122, 61),   # olive
    "C": (168, 90, 58),    # terracotta
    "D": (61, 107, 117),   # teal
}


def annotate_site_with_pins(site_base64: str, pins) -> tuple:
    """Burn the owner's A/B/C/D pin markers directly onto the site photo so
    Gemini sees a visual signal (impossible to miss) of which material goes
    on which surface. Returns (annotated_base64, (orig_w, orig_h)).

    Far more reliable than describing coordinates in text — Gemini routinely
    misinterprets 'upper-left' but cannot ignore a coloured circle drawn at
    the exact pixel."""
    try:
        if "base64," in site_base64:
            site_base64 = site_base64.split("base64,", 1)[1]
        img_bytes = base64.b64decode(site_base64)
        im = Image.open(BytesIO(img_bytes)).convert("RGB")
        w, h = im.size

        if not pins:
            out = BytesIO()
            im.save(out, format="JPEG", quality=92)
            out.seek(0)
            return base64.b64encode(out.read()).decode("utf-8"), (w, h)

        from PIL import ImageDraw, ImageFont
        draw = ImageDraw.Draw(im, "RGBA")

        # Pin radius scales with image size AND with pin density. With 1-4 pins
        # we can afford big readable markers (~4% of min dim). With 12+ pins we
        # have to shrink dramatically or the markers cover most of the photo
        # and Gemini can't see the room beneath them.
        n_pins = len(pins)
        if n_pins <= 4:
            r_factor = 0.040   # ~4%   — big, very readable
        elif n_pins <= 8:
            r_factor = 0.028   # ~2.8% — medium
        elif n_pins <= 14:
            r_factor = 0.020   # ~2%   — small but readable
        else:
            r_factor = 0.016   # ~1.6% — tiny, only used for high-density layouts (>14 pins)
        r = max(10, int(min(w, h) * r_factor))
        font_px = max(8, int(r * 1.05))
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", font_px)
        except Exception:
            # Vercel has no system fonts — Pillow >= 10.1 ships a scalable
            # built-in font, so pin letters stay readable at any size.
            try:
                font = ImageFont.load_default(size=font_px)
            except TypeError:
                font = ImageFont.load_default()
        ring = max(2, r // 8)  # thinner ring at small sizes

        for p in pins:
            letter = (getattr(p, "letter", None) or p.get("letter", "A")).upper()
            color = _PIN_COLORS.get(letter, _PIN_COLORS["A"])
            x = int((getattr(p, "x", None) if hasattr(p, "x") else p["x"]) * w)
            y = int((getattr(p, "y", None) if hasattr(p, "y") else p["y"]) * h)
            # White ring + coloured fill + white letter
            draw.ellipse([x - r - ring, y - r - ring, x + r + ring, y + r + ring], fill=(255, 255, 255, 235))
            draw.ellipse([x - r, y - r, x + r, y + r], fill=color + (255,))
            # Centre the letter
            try:
                bbox = draw.textbbox((0, 0), letter, font=font)
                tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
                draw.text((x - tw / 2 - bbox[0], y - th / 2 - bbox[1]), letter,
                          fill=(255, 255, 255, 255), font=font)
            except Exception:
                # Older Pillow fallback
                draw.text((x - r / 2, y - r / 2), letter, fill=(255, 255, 255, 255), font=font)

        out = BytesIO()
        im.save(out, format="JPEG", quality=92)
        out.seek(0)
        return base64.b64encode(out.read()).decode("utf-8"), (w, h)
    except Exception as e:
        logger.error(f"site annotation error: {e}")
        return site_base64, (None, None)


def add_watermark(image_base64: str) -> str:
    """Add HEDA logo watermark - bottom right, 8% width, 40px margin"""
    global watermark_logo_cache
    
    try:
        # Decode image
        image_bytes = base64.b64decode(image_base64)
        main_img = Image.open(BytesIO(image_bytes)).convert("RGBA")
        img_w, img_h = main_img.size
        logger.info(f"Adding watermark to image: {img_w}x{img_h}")
        
        # Reload logo if needed
        if watermark_logo_cache is None:
            load_watermark_logo()
        
        if watermark_logo_cache is None:
            raise RuntimeError("Watermark asset unavailable — render blocked")
        
        # Watermark size: 15% of image width
        wm_w = max(int(img_w * 0.15), 100)
        wm_h = int((watermark_logo_cache.height / watermark_logo_cache.width) * wm_w)
        
        # Resize
        wm = watermark_logo_cache.resize((wm_w, wm_h), Image.Resampling.LANCZOS)
        
        # Apply 70% opacity (more visible)
        r, g, b, a = wm.split()
        a = a.point(lambda x: int(x * 0.7))
        wm = Image.merge("RGBA", (r, g, b, a))
        
        # Position: bottom-right, 40px margin
        margin = 40
        pos_x = img_w - wm_w - margin
        pos_y = img_h - wm_h - margin
        
        # Paste watermark
        main_img.paste(wm, (pos_x, pos_y), wm)
        logger.info(f"Watermark added: {wm_w}x{wm_h} at ({pos_x},{pos_y})")
        
        # Convert to JPEG
        output = BytesIO()
        main_img.convert("RGB").save(output, format="JPEG", quality=90)
        output.seek(0)
        
        return base64.b64encode(output.read()).decode('utf-8')
        
    except RuntimeError:
        # Watermark asset genuinely missing — bubble up so the render row is
        # marked failed. Never silently ship an unwatermarked image.
        raise
    except Exception as e:
        logger.error(f"Watermark error: {e}", exc_info=True)
        return image_base64

def make_thumbnail(image_base64: str, max_w: int = 600) -> str:
    """Generate a small thumbnail (≤max_w wide) for gallery list — reduces payload."""
    try:
        im = Image.open(BytesIO(base64.b64decode(image_base64))).convert("RGB")
        w, h = im.size
        if w > max_w:
            scale = max_w / w
            im = im.resize((max_w, int(h * scale)), Image.Resampling.LANCZOS)
        out = BytesIO()
        im.save(out, format="JPEG", quality=80)
        out.seek(0)
        return base64.b64encode(out.read()).decode("utf-8")
    except Exception as e:
        logger.error(f"Thumbnail error: {e}")
        return image_base64


# Models
class ProductInput(BaseModel):
    image_base64: str
    role: Optional[str] = "accent"  # "main" or "accent"
    scale_type: Optional[str] = "cutout"  # "cutout" (small physical swatch) or "sheet" (miniature of full 8x4 ft sheet)

class SitePin(BaseModel):
    """User-placed marker on the site image indicating WHICH product surface
    should be rendered with WHICH material. Coordinates are normalized
    (0.0 – 1.0) relative to the site image's natural width/height.

    Optional hint fields are Phase 2 — fully backward-compatible. When unset,
    Gemini falls back to auto-detection (the strong Phase 1 prompt rules)."""
    letter: str  # "A" / "B" / "C" / "D" — maps to products[0..3] in order
    x: float
    y: float
    # OPTIONAL hints (Phase 2) — all default to None / False so existing
    # payloads continue to work unchanged.
    surface_type: Optional[str] = None      # e.g. "wardrobe-shutter", "drawer-front", "tv-back-wall"
    treatment: Optional[str] = None         # e.g. "vertical-fluted", "shaker-frame", "bookmatched"
    is_open_fixture: Optional[bool] = False  # "this carcass is open — please add the shutter"


class GenerateRequest(BaseModel):
    scene_id: str
    products: List[ProductInput]
    styles: List[str] = []  # modern, traditional, minimal, aesthetic
    site_image_base64: Optional[str] = None  # Optional raw site/wall photo — apply products to THIS space
    site_pins: Optional[List[SitePin]] = None  # Owner-placed surface markers (only valid with site_image_base64)
    quality: Optional[str] = "hero"  # legacy field, ignored — Hero is the only render mode
    variation_seed: Optional[str] = None  # Per-render creative nudge for Roll-the-Dice (distinct angles/lighting)
    idempotency_key: Optional[str] = None  # Client-minted per user action; retried POSTs with the same key return the existing job instead of starting a duplicate billed render.

class AdminLoginRequest(BaseModel):
    password: str

class LoginRequest(BaseModel):
    email: str
    password: str

class CreateUserRequest(BaseModel):
    email: str
    name: str
    password: str
    role: Optional[str] = "staff"  # "staff" or "owner"

class UpdateUserRequest(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    password: Optional[str] = None
    role: Optional[str] = None  # "staff" or "owner"
    render_cap_override: Optional[int] = None  # >=0 sets; -1 clears; None ignored


class RenderCapsUpdate(BaseModel):
    per_user_24h: Optional[int] = None
    global_24h: Optional[int] = None

class UpdateSessionRequest(BaseModel):
    nickname: Optional[str] = None


class EditImageRequest(BaseModel):
    image_base64: str
    instruction: str
    scene_id: Optional[str] = None
    parent_id: Optional[str] = None


class FeedbackRequest(BaseModel):
    rating: str  # "up" or "down"
    note: Optional[str] = None


class PinRequest(BaseModel):
    pinned: bool


class TitleRequest(BaseModel):
    title: Optional[str] = None

# Scenes
SCENES = [
    {"id": "wardrobe", "name": "Wardrobe", "icon": "wardrobe", "preview": "https://images.unsplash.com/photo-1558997519-83ea9252edf8?w=400"},
    {"id": "kitchen", "name": "Kitchen", "icon": "kitchen", "preview": "https://images.unsplash.com/photo-1556909114-f6e7ad7d3136?w=400"},
    {"id": "bed-back", "name": "Bed Back Panel", "icon": "bed", "preview": "https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?w=400"},
    {"id": "tv-unit", "name": "TV Unit", "icon": "tv", "preview": "https://images.unsplash.com/photo-1593359677879-a4bb92f829d1?w=400"},
    {"id": "home-theater", "name": "Home Theater", "icon": "film", "preview": "https://images.unsplash.com/photo-1536440136628-849c177e76a1?w=400"},
    {"id": "living-room", "name": "Living Room", "icon": "sofa", "preview": "https://images.unsplash.com/photo-1618221195710-dd6b41faaea6?w=400"},
    {"id": "bedroom", "name": "Bedroom", "icon": "moon", "preview": "https://images.unsplash.com/photo-1522771739844-6a9f6d5f14af?w=400"},
    {"id": "ceiling", "name": "Ceiling", "icon": "ceiling", "preview": "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?w=400"},
    {"id": "main-door", "name": "Main Door", "icon": "main-door", "preview": "https://images.unsplash.com/photo-1558618047-3c8c76ca7d13?w=400"},
    {"id": "bedroom-door", "name": "Bedroom Door", "icon": "bedroom-door", "preview": "https://images.unsplash.com/photo-1556228720-195a672e8a03?w=400"},
]

# ---------------------------------------------------------------------------
# Creative variation pools — randomised per render so two clicks on the SAME
# product / scene produce meaningfully different architect-grade renders.
# These touches NEVER override the strict material-fidelity / scene rules;
# they only nudge mood, camera, lighting and styling so the customer sees a
# fresh take each time. Add / remove freely — picks are independent.
# ---------------------------------------------------------------------------
import random

# --- Per-scene styling pools (rotated every render to kill the "fingerprint" look) ---
RUG_VARIANTS = [
    "a vintage Persian rug in faded rust and cream",
    "a tonal jute + wool layered rug in oat and warm beige",
    "a hand-knotted Moroccan beni-ourain rug in cream with subtle black diamond pattern",
    "a contemporary abstract rug in muted earth tones (sand, terracotta, charcoal)",
    "a Turkish kilim runner in soft ochre and umber",
    "a plush solid cream / oat wool rug",
    "a soft sage-green and cream geometric rug",
    "a warm taupe shearling-look rug with subtle texture",
    "a tonal striped flat-weave rug in cream and warm grey",
    "no rug at all — the herringbone oak floor reads as the texture",
]

FLOOR_ACCENT_VARIANTS = [
    "a tall sculptural floor lamp (Mantis or Serge Mouille style) leaning into the corner",
    "a curved bouclé accent armchair in oat or terracotta tucked into the corner",
    "a tall planter with a fiddle-leaf fig in a textured ceramic pot",
    "a slim leaning floor mirror in a brass frame",
    "a low travertine plinth holding a single sculptural ceramic vessel",
    "a tall slender olive tree in a stoneware pot",
    "a bouclé pouf paired with a side stool stacked with art books",
    "a cluster of three hand-thrown ceramic floor vases of varying heights",
    "a low wooden bench with a folded throw and a single framed print leaning against the wall",
    "an antique-brass standing candelabra with three pillar candles",
]

WALL_ART_VARIANTS = [
    "ONE large abstract painting in a slim oak frame",
    "ONE large muted landscape photograph in a thin brass frame",
    "a curated trio of slim brass-framed B/W prints in a tight grid",
    "ONE arched antique mirror in a brushed-brass frame",
    "a single textile / tapestry art piece (mud-cloth or hand-woven) hung unframed",
    "ONE oversized ink-and-wash artwork in a slim black frame",
    "a sculptural three-dimensional wall installation (geometric brass or ceramic relief)",
    "a single large monochrome study (deep terracotta or olive solid colour) in an oak frame",
]

# Runner-style rugs for corridors / foyers / kitchen islands — same idea as
# RUG_VARIANTS but proportioned long-and-narrow.
RUNNER_VARIANTS = [
    "a faded vintage Turkish runner in muted rust and cream",
    "a hand-loomed Moroccan runner in oat and black diamond pattern",
    "a tonal jute + wool runner in warm beige with subtle stripes",
    "a slim flat-weave kilim runner in soft ochre and umber",
    "a plain plush wool runner in oat / cream with hand-finished edges",
    "a contemporary geometric runner in muted sage and cream",
    "a charcoal-and-cream striped runner in flat-weave cotton",
    "no runner at all — the warm oak / herringbone floor reads cleanly",
]

# Vanity / dressing-console mirror styles for the master bedroom — rotates so
# every bedroom render doesn't reuse the same standing mirror.
VANITY_MIRROR_VARIANTS = [
    "a tall arched standing mirror in a slim antique-brass frame",
    "a round oversized vanity mirror in a brushed-brass frame mounted on the wall above the console",
    "a curved cathedral-style standing mirror in a thin matte-black frame",
    "an arched gallery wall of three small vintage mirrors instead of one large mirror",
    "no mirror — a pair of arched wall sconces flanking a framed B/W portrait above the console",
    "a slim leaning oak-framed mirror tucked against the wall beside the console",
    "an oval pivot mirror in a polished-brass frame on a slim stand",
]


def pick_styling_kit() -> dict:
    """Return a fresh per-render styling kit. The scene prompts substitute
    {rug}, {floor_accent}, {wall_art}, {runner}, {vanity_mirror} so the same
    scene rotates its rugs/decor/art/mirror each call and stops looking like
    a fingerprint of the previous render."""
    return {
        "rug": random.choice(RUG_VARIANTS),
        "floor_accent": random.choice(FLOOR_ACCENT_VARIANTS),
        "wall_art": random.choice(WALL_ART_VARIANTS),
        "runner": random.choice(RUNNER_VARIANTS),
        "vanity_mirror": random.choice(VANITY_MIRROR_VARIANTS),
    }


def friendly_llm_error(err: Exception, is_owner: bool = False) -> HTTPException:
    """Translate raw Gemini SDK errors into user-friendly HTTPExceptions.
    Staff see a vague message; the owner sees what to fix."""
    msg = str(err) or ""
    low = msg.lower()
    if "billing" in low or "quota" in low or "resource_exhausted" in low or "429" in low or "rate limit" in low:
        if "billing" in low or ("quota" in low and "per day" in low):
            detail = (
                "Google AI quota / billing limit reached on GEMINI_API_KEY. Check billing in Google AI Studio."
                if is_owner else "Render service is paused. Please try again shortly."
            )
            return HTTPException(status_code=402, detail=detail)
        return HTTPException(status_code=429, detail="High demand right now — please retry in a few seconds.")
    if "api key" in low or "api_key" in low or "permission" in low or "401" in low or "403" in low:
        detail = (
            "Google AI rejected the API key. Check GEMINI_API_KEY in Vercel."
            if is_owner else "Render service is paused. Please try again shortly."
        )
        return HTTPException(status_code=500, detail=detail)
    if "safety" in low or "blocked" in low or "prohibited" in low:
        return HTTPException(
            status_code=400,
            detail="The AI declined this request. Please try a different sample or scene.",
        )
    if "503" in low or "unavailable" in low or "overloaded" in low or "500" in low:
        return HTTPException(status_code=503, detail="Google AI is busy right now. Please try again in 30 seconds.")
    return HTTPException(status_code=500, detail="Couldn't complete this render. Please try again.")


# Real-model-call meter (Feb 2026)
# ---------------------------------------------------------------------------
# We stopped estimating spend as (renders × flat rate) and started counting
# actual model calls per provider. Every path that reaches an upstream
# generation records ONE row here, including calls that timed out or came
# back empty — those still bill upstream. The health-check probe uses the
# free count_tokens endpoint so it is NOT recorded.
MODEL_PRICES_USD = {
    "gemini-3-pro-image-preview": 0.134,
    "gemini-3.1-flash-image": 0.045,
}
DEFAULT_MODEL_PRICE_USD = 0.134  # unknown model → assume most expensive, never free


def _get_model_prices() -> dict:
    """Return the effective per-model USD price map. Honours the optional
    MODEL_PRICES_JSON env override, falls back to MODEL_PRICES_USD if the
    override is missing, empty, or unparseable."""
    raw = (os.environ.get("MODEL_PRICES_JSON") or "").strip()
    if not raw:
        return dict(MODEL_PRICES_USD)
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return {str(k): float(v) for k, v in parsed.items()}
        logger.warning("MODEL_PRICES_JSON must be a JSON object; using defaults")
    except Exception as e:
        logger.warning(f"MODEL_PRICES_JSON parse failed ({e}); using defaults")
    return dict(MODEL_PRICES_USD)


async def _record_model_call(model: str, outcome: str) -> None:
    """Fire-and-forget meter insert. WRAPPED so it can never propagate an
    error into any render path — metering must never fail a render."""
    try:
        await db.model_calls.insert_one({
            "model": model,
            "outcome": outcome,
            "created_at": datetime.now(timezone.utc),
        })
    except Exception as e:  # noqa: BLE001 — intentionally swallow everything
        logger.debug(f"model_calls insert failed (non-fatal): {e}")


async def _resolve_caps(user: dict) -> tuple:
    """Return (effective_per_user_cap, global_cap). Reads live settings
    from db.settings/_id=render_caps; falls back to the env-seeded
    module constants if the doc is missing so the app is never capless
    or dead-locked. A per-user override on the user document, when it is
    an int, wins over the global per_user_24h setting. 0/negative means
    unlimited for either cap."""
    per_user = RENDER_CAP_PER_USER_24H
    global_cap = RENDER_CAP_GLOBAL_24H
    try:
        doc = await db.settings.find_one({"_id": "render_caps"})
        if doc:
            if isinstance(doc.get("per_user_24h"), int):
                per_user = doc["per_user_24h"]
            if isinstance(doc.get("global_24h"), int):
                global_cap = doc["global_24h"]
    except Exception as e:  # noqa: BLE001
        logger.warning(f"_resolve_caps settings read failed, using env: {e}")
    override = user.get("render_cap_override") if isinstance(user, dict) else None
    if isinstance(override, int):
        per_user = override
    return per_user, global_cap


async def _gemini_direct_image(
    *,
    prompt: str,
    image_b64_list: List[str],
    timeout: float = 150.0,
    model: str = "gemini-3-pro-image-preview",
    aspect_ratio: Optional[str] = None,
) -> Optional[str]:
    """Generate / edit an image via the owner's Gemini API key.

    Returns the output image as base64, or None if no key / SDK. Raises on
    Gemini errors (and asyncio.TimeoutError on timeout).

    NOTE: on timeout the Google call keeps running in its thread and is
    still billed — callers must NOT fire a second call after a timeout."""
    key = os.getenv("GEMINI_API_KEY")
    if not (key and _GENAI_AVAILABLE):
        return None

    def _decode(b64_str: str) -> bytes:
        if "base64," in b64_str:
            b64_str = b64_str.split("base64,", 1)[1]
        return base64.b64decode(b64_str)

    def _run() -> str:
        client = _genai.Client(api_key=key)
        parts: List[Any] = [_genai_types.Part.from_text(text=prompt)]
        for b in image_b64_list:
            try:
                parts.append(
                    _genai_types.Part.from_bytes(
                        data=_decode(b),
                        mime_type="image/jpeg",
                    )
                )
            except Exception as decode_err:
                logger.warning(f"Skipping malformed input image: {decode_err}")
        # IMPORTANT: disable Automatic Function Calling (AFC) retry storm.
        # By default the SDK silently retries up to 10 times when Gemini
        # returns 503s. During Google outages this burns our entire timeout
        # budget while the user stares at a spinner. With AFC disabled we
        # fail fast → caller falls back to Emergent proxy → user gets
        # either a result OR a clear error within ~30s instead of ~120s.
        afc_cfg = None
        try:
            afc_cfg = _genai_types.AutomaticFunctionCallingConfig(
                disable=True,
                maximum_remote_calls=1,
            )
        except Exception:
            # Older SDK versions may not have AFC config — that's fine.
            pass
        gen_config_kwargs = {"response_modalities": ["IMAGE"]}
        if afc_cfg is not None:
            gen_config_kwargs["automatic_function_calling"] = afc_cfg
        # Ask Gemini for the right shape up-front instead of cropping later.
        if aspect_ratio:
            try:
                img_kwargs = {"aspect_ratio": aspect_ratio}
                if "pro" in model and RENDER_IMAGE_SIZE in ("1K", "2K", "4K"):
                    img_kwargs["image_size"] = RENDER_IMAGE_SIZE
                gen_config_kwargs["image_config"] = _genai_types.ImageConfig(**img_kwargs)
            except Exception as cfg_err:  # older SDK — fall back to post-crop
                logger.debug(f"ImageConfig unavailable: {cfg_err}")
        resp = client.models.generate_content(
            model=model,
            contents=[_genai_types.Content(role="user", parts=parts)],
            config=_genai_types.GenerateContentConfig(**gen_config_kwargs),
        )
        candidates = getattr(resp, "candidates", None) or []
        for cand in candidates:
            content = getattr(cand, "content", None)
            if not content:
                continue
            for p in getattr(content, "parts", None) or []:
                inline = getattr(p, "inline_data", None)
                if inline and getattr(inline, "data", None):
                    raw = inline.data
                    # SDK may give us bytes OR base64 string; normalize to b64.
                    if isinstance(raw, bytes):
                        return base64.b64encode(raw).decode("ascii")
                    return raw  # already base64 str
        raise RuntimeError("Gemini returned no image data")

    # Meter wrapper — record EXACTLY ONE row per invocation past the key
    # guard, with matching outcome. Timeout / empty / error still bill
    # upstream, so they must be counted. Re-raises every exception
    # unchanged; return value unchanged.
    try:
        result = await asyncio.wait_for(asyncio.to_thread(_run), timeout=timeout)
        await _record_model_call(model, "ok" if result else "empty")
        return result
    except asyncio.TimeoutError:
        await _record_model_call(model, "timeout")
        raise
    except RuntimeError as e:
        if "no image data" in str(e).lower():
            await _record_model_call(model, "empty")
        else:
            await _record_model_call(model, "error")
        raise
    except Exception:
        await _record_model_call(model, "error")
        raise


DEFAULT_SCENE_PROMPTS = {
    "wardrobe": (
        "Editorial 2026 intimate dressing-nook wardrobe in an upscale Indian master bedroom — "
        "magazine-grade architectural 3/4 hero shot, late-evening amber mood, candle-lit and curated like a private boutique. "
        "PALETTE: cognac leather, antique brass, smoked glass, cream plaster, jewel-toned velvet (emerald or burgundy accent). "
        "TIME-OF-DAY: 8 pm — warm 2700K table-lamp pools + cove glow, no daylight, deep contact shadows, soft amber atmosphere. "
        "WALL & ARCHITECTURE (CRITICAL — REAL-WORLD PRACTICAL): the wardrobe sits against a FLAT VERTICAL WALL (real wardrobes are never built into curved walls — the wall plane MUST be a straight flat wall, not curved, not arched, not concave, not a half-cylinder). "
        "The wardrobe itself is full-height (≈2.7 m) and handleless push-to-open with 4–6 bays. Soft architectural details ARE allowed: gentle rounded-radius top corners on the SHUTTERS, a subtle arched profile on the OPEN-SHELF NICHE opening, and curves on the foreground furniture — but the WALL PLANE behind the wardrobe stays perfectly flat. "
        "Slim PVD champagne reveals (≈8 mm) between bays, hidden 2700K LED in the reveals. "
        "DESIGNED MIX (mandatory variety — never a flat row of identical shutters): "
        "(a) ONE bay = backlit OPEN-SHELF DISPLAY with 3 shelves styled with folded cashmere sweaters, a cognac leather handbag, a small jewellery tray, two amber perfume bottles, a brass sculptural object and ONE framed B/W portrait; "
        "(b) ONE bay = slim glass-profile shutter with fluted / ribbed glass in black or champagne anodised aluminium frame, softly revealing styled interior (folded shirts on rattan trays, soft accent light inside); "
        "(c) ONE bay = smoked-mirror or antique-bronze mirror panel (NOT in the customer's material) for proportion. "
        "FOREGROUND STYLING (boutique mood, no living-room props): a tactile velvet or bouclé pouf in jewel tone, {rug}, {floor_accent}, a single scented candle and a folded cashmere throw. NO sofa, NO TV, NO kitchen items, NO large planter inside the wardrobe frame (only a small dried-stem branch in a low vessel is acceptable). "
        "WALL BACKDROP: warm cream micro-cement on the surrounding visible wall planes, with {wall_art} on the adjacent wall (not behind the wardrobe). Cove ceiling light + one sculptural brass wall sconce. Warm oak / herringbone flooring. "
        "The customer's uploaded material is the HERO surface on the SOLID wardrobe shutters ONLY (never on the glass / mirror / open bays) — render its grain, tone and finish exactly as in the sample."
    ),
    "kitchen": (
        "Editorial 2026 bright modular island kitchen for an upscale Indian apartment — "
        "magazine-grade architectural wide-shot, eye-level, FRESH MORNING mood, sun-drenched and lived-in like a cookbook cover shoot. "
        "PALETTE: white calacatta marble, copper, fresh greens, sun-bleached oak, terracotta, soft cream. "
        "TIME-OF-DAY: 9 am — soft daylight streaming through linen drapery, bright and airy, crisp shadows, fresh atmosphere. "
        "ARCHITECTURE: central island ≈2.4 m with FULL waterfall calacatta countertop (stone flowing down both visible sides), gently curved island end (no harsh 90° corner), handleless base + tall units along the back wall, the customer's material as the HERO surface on island sides + tall-unit shutters with PVD champagne channel pulls. "
        "DESIGNED MIX (mandatory): "
        "(a) ONE section of OPEN FLOATING SHELVES (slim brass brackets or solid oak) styled with matte cream ceramic jars, a stack of cookbooks, fresh basil and rosemary in terracotta pots, a brass mortar and pestle, two amber-glass olive-oil bottles, ONE framed botanical print; "
        "(b) ONE glass-profile display cabinet (fluted glass with slim black or champagne aluminium frame) showcasing styled crockery and crystal glassware; "
        "(c) tall units flanking a recessed niche for the hob / chimney with a marble back-splash slab. "
        "KITCHEN-SPECIFIC STYLING (no living-room / bedroom props): a wooden cutting board with a fresh sourdough loaf + a kitchen knife resting beside, a marble fruit bowl with lemons and oranges, a glass jug of fresh water with citrus slices, a sculptural stoneware vase with fresh eucalyptus stems on the island, a small matte-cream espresso machine, a linen tea towel folded over the island edge, a copper saucepan on the hob. Two designer bar stools (leather + brass or cane + walnut) at the breakfast counter. "
        "BIOPHILIC: ONE young olive tree in a textured terracotta planter in the corner — NO fiddle-leaf, NO bird-of-paradise (those belong in the living room). "
        "LIGHTING: cluster of 3 sculptural pendants over the island (Apparatus or Tom Dixon style in burnished brass), under-cabinet 3000K LED strip, cove ceiling light. Warm oak / herringbone flooring with {runner} along the island. "
        "The customer's material is the HERO surface on cabinetry — render exactly per sample. Glass / open shelves / marble are accent surfaces, NEVER override the hero finish. NO TV, NO sofa, NO bed."
    ),
    "bed-back": (
        "Editorial 2026 calm bedroom feature wall + bed for an upscale Indian master bedroom — "
        "magazine-grade architectural 3/4 hero shot, eye-level, SOFT DAWN mood, gauzy and serene like a five-star suite at sunrise. "
        "PALETTE: oatmeal, dusty rose, taupe, soft champagne brass, white linen, warm walnut. "
        "TIME-OF-DAY: 6:30 am — soft pre-sunrise light filtering through gauzy linen drapery, hushed and serene, gentle long shadows, dawn-blue tint mixing with warm cove glow. "
        "MUST INCLUDE A FULL KING-SIZE BED in the foreground (the bed is mandatory — never render just the wall): low-profile platform bed with full-width upholstered bouclé or channel-tufted velvet headboard in warm oat / camel, layered bedding — crisp white linen sheet, a textured throw blanket folded at the foot in dusty rose, two euro pillows + two standard pillows + a small lumbar accent, two symmetrical bedside tables (slim travertine or fluted walnut) with sculptural brass pendant lights dropping from the ceiling on slim cords at asymmetric heights. "
        "ON EACH BEDSIDE (no kitchen / living-room props): a small stack of hardback poetry / design books, a ceramic carafe with a glass tumbler, a single fresh stem in a bud vase, a folded reading-glasses case on one side, a small brass alarm clock on the other. "
        "BEHIND the headboard: the HERO feature wall — full floor-to-ceiling panelled wall in the customer's veneer / laminate, split into 3–5 vertical panels with thin PVD champagne reveals (≈6 mm), hidden cove LED wash behind the headboard glowing on the hero panels. "
        "The hero panelled wall behind the bed stays CLEAR — NO artwork, NO frames, NO mirrors, NO shelves on it; the customer's material IS the feature. "
        "FOREGROUND FLOOR / OBJECTS: {rug} extending past the bed, a small upholstered bench in linen at the foot of the bed, {floor_accent}. NO sofa, NO TV, NO desk. "
        "Linen drapery on a tall window admitting dawn light, warm oak flooring. "
        "Composition: bed occupies the lower 35–45% of frame, hero wall occupies the upper 55–65%. "
        "The customer's material is applied to the back panels behind the bed — render exactly per sample."
    ),
    "tv-unit": (
        "Editorial 2026 floating TV media wall for an upscale Indian living room — "
        "magazine-grade architectural wide-shot, eye-level, GOLDEN-HOUR-TO-DUSK mood, warm amber evening like a film still. "
        "PALETTE: charcoal, walnut, burnished brass, deep teal accent, warm amber lamp glow, cream upholstery. "
        "TIME-OF-DAY: 7 pm — warm 2700K lamp pools dominate, last sliver of golden daylight from one side, deep amber atmosphere, cinematic contrast. "
        "ARCHITECTURE: full-width floor-to-ceiling feature wall clad in the customer's HERO material in vertical panels with slim PVD champagne reveals, 75-inch ultra-thin TV floated centrally with hidden cable management, floating walnut or charcoal-stone console below the TV (≈2.4–3 m wide) with handleless push-open drawers. "
        "TWO open asymmetric niches flanking the TV with integrated warm 2700K LED backlight — each styled DIFFERENTLY to feel collected, not symmetrical: "
        "(a) LEFT niche: a stack of 3 design / photography books + a small bronze sculpture + a low ceramic bowl with brass spheres; "
        "(b) RIGHT niche: a single bonsai or small olive sapling + a framed B/W photograph leaning against the back + a candle in an amber glass holder + a vintage brass camera as a curated object. "
        "CONSOLE-TOP styling: a curated trio — a sculptural ceramic vase with dried palm fronds, a low brass tray holding two stacked design books and a single tumbler, an artisanal lamp with a pleated linen shade casting a warm pool. "
        "FOREGROUND (must be visible to anchor scale): a low curved bouclé sofa partially in frame, mixed layered cushions (linen + velvet + embroidered), a chunky knit throw casually draped, a large round travertine or burl-wood coffee table styled with a fresh flower arrangement + stacked coffee-table books + a brass tray with a candle. "
        "FLOOR: warm oak / herringbone with {rug}. "
        "LIGHTING: warm cove wash at floor and ceiling, ONE sculptural arc floor lamp (Flos Arco or Vibia style) leaning over the sofa, {floor_accent}. NO bed, NO kitchen items, NO dining table. "
        "The customer's material is the HERO surface on the feature wall — render exactly per sample."
    ),
    "home-theater": (
        "Editorial 2026 luxury private home theater for an upscale Indian villa — "
        "magazine-grade architectural 3/4 hero shot, DEEP CINEMATIC NIGHT mood, dark moody chamber like a member's-club screening room. "
        "PALETTE: cognac leather, oxblood, antique brass, deep burgundy carpet, dark charcoal walls, smoke. "
        "TIME-OF-DAY: 10 pm — no daylight, only accent lighting (cove wash, slat-edge LEDs, floor path LEDs, two amber reading lamps), deep contact shadows, dramatic chiaroscuro. "
        "ARCHITECTURE: side and back walls clad in the customer's HERO material as acoustic vertical-slat panels (slat-on-felt construction — keep the customer's surface texture EXACTLY as in sample, slats are ARCHITECTURAL not material), tiered seating with premium cognac-leather recliners on a raised stepped platform (front row of 4 + back row of 3), each chair with a folded cashmere throw and a lumbar pillow, starry-sky fiber-optic ceiling with subtle constellation pattern + cove LED border, 120-inch micro-LED / projection screen on the front wall (kept dark acoustic-velvet neutral — NEVER clad in the customer's material). "
        "THEATRE-SPECIFIC STYLING (no living-room / bedroom / kitchen props): "
        "(a) a dark walnut side console between the rows with an antique-brass table lamp + a crystal whisky decanter and two cut-crystal tumblers on a small leather tray + a single brass sculpture; "
        "(b) ONE elegantly framed vintage film poster or moody abstract art piece on a side reveal panel; "
        "(c) two slim side tables flanking the front row with brass reading lamps and a small open book on each; "
        "(d) a slim built-in popcorn / espresso nook in the back wall corner with brass accents and a single ceramic bowl. "
        "FLOOR: deep-pile burgundy or charcoal patterned carpet, soft contact shadows, PBR leather and fabric realism. NO planters, NO daylight, NO sofa (only recliners), NO bright accents. "
        "The customer's material is the HERO surface on the side acoustic-slat walls."
    ),
    "living-room": (
        "Editorial 2026 luxury Indian living room — magazine-grade architectural wide-shot, eye-level, BRIGHT GOLDEN-AFTERNOON mood, gallery-like and bright like an AD India cover. "
        "PALETTE: cream, terracotta, olive green, walnut, vintage Persian rust, champagne brass. "
        "TIME-OF-DAY: 4 pm — warm golden afternoon light flooding through a tall arched window, soft long shadows, bright and inviting atmosphere. "
        "ARCHITECTURE: feature wall in the BACKGROUND clad in the customer's HERO material (3–4 tall vertical panels with thin PVD champagne reveals, hosting a soft arched backlit niche with ONE sculptural object — bronze figurine or hand-thrown ceramic vessel). "
        "GALLERY WALL: on the adjacent wall (NOT the hero wall), a curated GALLERY of 4–6 framed artworks (mix of slim brass frames, oak frames, sizes varied) in a thoughtful composition — abstract paintings, B/W photographs, one botanical print. (This is the defining living-room element — must be visible.) "
        "FURNITURE: curved low-profile bouclé sofa in cream / oat with layered cushions (linen, embroidered, terracotta velvet) and a chunky knit throw, TWO contrast accent chairs in rust or terracotta velvet flanking, a round travertine or burl-wood coffee table styled with a brass tray holding two stacked design books + a fresh flower arrangement in a sculptural vase + a candle in amber glass + a small stoneware bowl, {rug}. "
        "SIDEBOARD: floating walnut sideboard along one wall with handleless push-open drawers, top styled with a tall sculptural ceramic table lamp + a stack of art books + a small brass sculpture + a vase with dried palm fronds. "
        "BIOPHILIC: a tall fiddle-leaf fig in a textured cane planter in the corner + a medium olive tree or large monstera beside the sideboard in a stoneware planter. "
        "LIGHTING: tall arched window with linen drapery filtering golden daylight, cove lighting perimeter, ONE sculptural designer pendant overhead (Apparatus Cloud / Flos style), a slim arc floor lamp leaning over the sofa, a small table lamp on the sideboard for layered warm pools. "
        "Warm oak / herringbone flooring. NO TV, NO bed, NO kitchen items, NO dining table. "
        "The customer's material is the HERO surface on the feature wall — render exactly per sample."
    ),
    "bedroom": (
        "Editorial 2026 full luxury Indian master bedroom composition — magazine-grade architectural wide-shot, LATE-AFTERNOON HUSHED mood, layered indirect light like a serene suite at 5 pm. "
        "PALETTE: oat, sand, soft champagne brass, smoky taupe, white linen, dusty rose, warm walnut. "
        "TIME-OF-DAY: 5 pm — late-afternoon daylight diffused through linen drapery + cove glow already on, layered warm light, serene atmosphere. "
        "MUST INCLUDE IN ONE FRAME: a king-size bed centred against a feature wall, a floor-to-ceiling wardrobe along the side wall, AND a small dressing console / vanity. "
        "The customer's HERO material is applied to BOTH the wardrobe shutters AND the bed back-panel feature wall (consistent material story). "
        "BED: low-profile platform with upholstered bouclé / velvet headboard in oat, crisp white linen + a textured throw in dusty rose folded at the foot, layered euro + standard pillows + a small lumbar accent, two symmetrical brass pendant lights dropping over the bedsides, bedside tables with stacked books + bud vase + small lamp. "
        "WARDROBE (designed mix mandatory): handleless push-to-open, ONE bay as an OPEN-SHELF DISPLAY styled with folded sweaters + perfume bottles + a small leather handbag + a framed B/W photograph + a brass sculpture, ONE bay with a glass-profile fluted-glass shutter in slim aluminium frame revealing styled interior, ONE bay with a smoked-mirror accent (NOT in the customer's material). "
        "DRESSING CONSOLE: slim fluted-walnut vanity with {vanity_mirror} + arch wall sconces flanking, top styled with a perfume tray (3 amber bottles), a small dish for jewellery, a sculptural object, a stem in a bud vase, an upholstered velvet stool in dusty rose. "
        "WALL ABOVE BED: keep the material-clad bed-back panel CLEAR — no artwork, frames or mirrors on it. "
        "FLOOR: warm oak / herringbone with {rug} under the bed, {floor_accent} in one corner, an upholstered leather bench at the foot of the bed. "
        "CEILING: stepped cove-lit with hidden 2700K LED + ONE sculptural pendant. Linen drapery on a tall window. NO TV, NO sofa, NO kitchen items, NO dining table. "
        "The customer's material is the HERO surface on wardrobe (solid bays only) + bed back panel — render exactly per sample."
    ),
    "ceiling": (
        "Editorial 2026 luxury multi-level false ceiling for an upscale Indian living room or master bedroom — "
        "magazine-grade architectural shot at a LOW-ANGLE LOOKING UP at the ceiling (the ceiling is the HERO of the frame, room below is supporting context), MIDDAY ARCHITECTURAL mood, bright clean light like a published architecture-magazine detail shot. "
        "PALETTE: white plaster, warm oak veneer, soft champagne brass, warm gold cove glow, sky-blue daylight wash. "
        "TIME-OF-DAY: 12 noon — bright midday daylight from a tall window in soft focus, mixed with warm 2700K cove glow, clean architectural atmosphere. "
        "CEILING ARCHITECTURE (the star of the frame, must occupy ≥60% of the image): stepped gypsum perimeter with hidden cove LED border (warm 2700K wash on the upper walls), central rectangular or gently curved drop panel finished in the customer's wooden veneer / laminate as the HERO surface, thin PVD champagne reveal framing the drop, a SCULPTURAL CLUSTER PENDANT or chandelier hanging from the centre (Bocci 28 / Apparatus Cloud / Lindsey Adelman Branching Bubble style — multiple suspended bulbs or sculptural glass cluster, dramatic and gallery-worthy). "
        "Gentle curves where the ceiling meets the wall — no harsh corners. Subtle textured paint or micro-cement on the upper walls visible. "
        "VISIBLE CONTEXT BELOW (kept small, in soft focus, just a glimpse to anchor scale — DO NOT fill the lower third with a styled room): the top of a curved bouclé sofa with one cushion, the edge of a coffee table with a single vase of fresh stems, the top of ONE tall planter visible. NO bed, NO TV, NO kitchen, NO full furniture composition. "
        "The customer's material is applied to the central wooden drop panel of the ceiling — render its grain, colour and finish exactly as in the sample."
    ),
    "main-door": (
        "Editorial 2026 luxury main entrance door for an upscale Indian villa / penthouse — "
        "architectural 3/4 angle photograph from the foyer side, WARM WELCOMING EVENING mood, dramatic chiaroscuro like a hotel entrance at 7 pm. "
        "PALETTE: travertine, antique brass, dark walnut, marble, deep navy or terracotta accent wall, warm amber lamp glow. "
        "TIME-OF-DAY: 7 pm — warm 2700K foyer lamps + a single recessed down-light above the door, no daylight, dramatic shadows, welcoming amber atmosphere. "
        "DOOR: tall 2.4–3.0 m floor-to-ceiling pivot or hinged main door, full-height single shutter (or asymmetric double leaf) finished in the customer's veneer / laminate as the HERO face. "
        "HANDLE (mandatory, intelligently chosen for style): "
        "for minimal / Japandi / hotel styles use a long full-height vertical pull bar (1.2–2.0 m) in PVD champagne, brushed brass, matte black or polished steel + a discreet flush smart fingerprint / digital lock; "
        "for European / contemporary Indian styles use a heavier ornate cast brass long handle with subtle detailing + a classic rosette lock plate; "
        "for maximalist styles use a chunky sculptural brass or bronze pull with a hand-finished feel. "
        "The handle finish must complement the customer's material colour — never clash. Thin PVD reveal framing the door, side wall in fluted stone / travertine cladding (NOT on the door material), marble or micro-cement threshold floor. "
        "FOYER-SPECIFIC STYLING (entrance ritual — no living-room sofa, no TV, no bed, no kitchen items): "
        "(a) a slim console table in fluted walnut or travertine beside the door styled with a tall sculptural vase holding fresh eucalyptus or olive stems + a small brass tray for keys + a leather catchall for wallet & sunglasses + a single ceramic dish + a stack of two design books + a reed diffuser in amber glass; "
        "(b) above the console: an arched antique mirror OR a large framed contemporary artwork; "
        "(c) ONE tall floor planter beside the console (olive tree in textured terracotta); "
        "(d) {runner} on the floor leading away from the door; "
        "(e) a brass coat-hook strip mounted on the side wall with a single linen jacket hanging; "
        "(f) ONE designer pendant or wall sconce providing warm key light. "
        "Layered 2700K lighting, magazine-grade architectural photo. "
        "The customer's material is applied to the door shutter face — render exactly per sample."
    ),
    "bedroom-door": (
        "Editorial 2026 premium internal bedroom door inside an upscale Indian apartment — "
        "architectural 3/4 angle photo from the corridor side, SERENE LATE-MORNING mood, soft directional light like a quiet hallway at 10 am. "
        "PALETTE: soft white plaster, warm oak, soft champagne brass, neutral tonal cream, oat runner. "
        "TIME-OF-DAY: 10 am — soft directional daylight from a window at one end of the corridor (in soft focus), gentle long shadows, serene minimal atmosphere. "
        "DOOR: floor-to-ceiling flush bedroom door (2.4 m tall) with concealed hinges, the customer's veneer / laminate applied to the full shutter as the HERO surface. "
        "HANDLE (mandatory, subtle): a slim modern lever-on-rose mortise handle (compact rectangular or rounded rose plate, ~110–130 mm lever) in a finish complementing the customer's material — PVD champagne / brushed brass for warm wooden tones, matte black or brushed nickel for cool / dark tones, polished brass for traditional. Position at standard 1.0 m height. Do NOT use a long full-height pull bar (that's a main-door element). "
        "Soft white plaster jamb / shadow-gap reveal around the door (no visible architrave). "
        "CORRIDOR-SPECIFIC STYLING (gallery hallway — no sofa, no TV, no bed, no kitchen items): "
        "(a) on the adjacent corridor wall: a curated GALLERY composition of 3–5 framed prints / artworks / B/W photographs in slim brass or oak frames in an elegant arrangement (the defining bedroom-door element); "
        "(b) {runner} along the corridor floor; "
        "(c) at the FAR END of the corridor in soft focus: a slim console table with ONE sculptural vase holding fresh stems, a tall slim planter (snake plant or olive branch) beside it, a small artwork above; "
        "(d) ONE brass wall sconce providing warm key light beside the door + indirect 2700K cove wash. "
        "Warm oak / herringbone flooring with a subtle threshold line, neutral textured paint or micro-cement on the corridor walls. Serene minimal lived-in composition. "
        "The customer's material is applied to the door shutter face — render exactly per sample."
    ),
}


DEFAULT_STYLES = [
    {"id": "european", "label": "European", "prompt": (
        "EUROPEAN classic — old-world elegance: framed panel walls with fine mouldings, cornices or coffered ceiling, "
        "parquet (chevron / herringbone / Versailles) floors, arched openings; palette of deep walnut / espresso, sage or olive, "
        "antique gold, cream, with a rich marble accent; tapestry, toile or verdure landscape panels and Persian rugs; "
        "pleated or paper chandeliers, ceramic table lamps, velvet ottomans, aged brass hardware. Timeless, layered, warm.")},
    {"id": "minimal", "label": "Minimal", "prompt": (
        "MINIMAL — soft, tonal and calm: beige / greige / warm white palette, interest comes from curves and texture not colour; "
        "flush handleless or sculpted half-moon / scalloped handles, arched or pill-shaped insets, plaster / limewash walls, "
        "rounded edges, integrated lit niches, very few props, generous empty space.")},
    {"id": "maximalist", "label": "Maximalist", "prompt": (
        "MAXIMALIST — bold, layered and collected, loud but curated: 2–3 saturated colours (oxblood / burgundy, olive, mustard, "
        "blush pink, teal or emerald) over a dark walnut base; pattern on pattern — botanical or chinoiserie murals, tapestry, "
        "animal print (cheetah, zebra), geometric wallpaper, kilim / Persian rugs, flame-stitch upholstery; curvy forms — wavy and "
        "scalloped headboards, arches with bobbin / bead trim, round and pill shapes, fluted furniture; statement lighting "
        "(glass-bubble or sculptural pendants), quirky ceramics, stacked books, patterned poufs. Warm, moody lamp light.")},
    {"id": "japandi", "label": "Japandi", "prompt": (
        "JAPANDI — Japanese calm meets Scandinavian warmth: light-to-mid oak, grid / shoji-style timber screens, woven rattan "
        "pendants, low deep seating, oatmeal and stone palette with one muted accent (olive or mustard), handmade stoneware, "
        "dried grasses, linen, slate or pale oak floors, soft daylight, uncluttered and natural.")},
    {"id": "contemporary-indian", "label": "Contemporary Indian", "prompt": (
        "CONTEMPORARY INDIAN — modern Indian luxury, rooted in craft but clean-lined: jaali lattice screens, carved square or "
        "coffered wood panels, cane / rattan insets in walnut or teak frames, hand-painted botanical panels, wavy upholstered "
        "headboards, turned-wood and bobbin details; palette of kumkum red / maroon, cream, teak and brass; block-print and "
        "floral textiles, brass lamps, Indian rugs.")},
    {"id": "hotel-luxe", "label": "Hotel Luxe", "prompt": (
        "HOTEL LUXE — five-star suite: full-height panelled or carved wood walls with recessed warm back-lighting, symmetrical "
        "layout, dark moody palette (chocolate, walnut, taupe, cream) with one rose or red accent, pill / oval relief panels, "
        "linear ceiling light slots, sculptural paper floor lamps, paired upholstered benches, velvet and bouclé, high-gloss "
        "stone accents. Quiet, expensive, perfectly lit.")},
]

DEFAULT_BLOCKS = {
    "material_rules": "╔══════════════════════════════════════════════════════════╗\n║   ABSOLUTE RULE #1 — MATERIAL FIDELITY (NON-NEGOTIABLE)   ║\n╚══════════════════════════════════════════════════════════╝\nThe attached sample images ARE the customer's actual products.\n- Render each material EXACTLY as it appears in its sample: same grain, figure, colour tone, gloss and finish.\n- DO NOT add fluting, reeding, grooves, carving, CNC patterns, 3D texture or embossing that is NOT in the sample (unless a pin explicitly requests a treatment).\n- If the sample is plain / smooth → the panels are plain / smooth. If the sample is fluted, carved or 3D-textured → render that exact texture.\n- Think of yourself as a photographer placing the real physical sample onto the furniture — you are not redesigning the material.\n- Design is added AROUND the material (unit shape, reveals between panels, handles in the carcass edge, cove lighting) — never ON it.",
    "combination_rules": 'COMBINATION RULES:\n- The MAIN material must be the dominant, unmistakable surface of the frame. Supporting elements (glass, mirror, open shelves, stone) stay secondary and smaller.\n- Every supplied material MUST be clearly visible — no accent reduced to a hairline or background sliver.\n- Goal: the viewer instantly understands how these {n} material(s) work together on a real unit.',
    "camera_output": '- Camera: 35mm full-frame architectural lens, perfectly vertical verticals, 2-point perspective (unless a creative direction below asks for a different angle).\n- Lighting: physically correct shadows, soft contact shadows, subtle ambient occlusion.\n- Materials: PBR-grade — accurate roughness, anisotropy on wood grain, micro-bevels at panel edges, no plastic look.\n- Composition: magazine-cover quality, curated and lived-in, never cluttered.\n- Output: 16:9 landscape. No text, no watermark. Indistinguishable from a real architectural photograph.',
    "site_rules": '═══════ FINISH-THE-SAME-ROOM (absolute priority) ═══════\nImage #1 IS the customer\'s room. Output = same room, fully finished. NOT a different room.\n\nGEOMETRY: output aspect = site aspect. Same camera angle, composition, framing, perspective. DO NOT crop, zoom, re-stage. Show the WHOLE room from Image #1 at the SAME size/position — walls, windows, doors, fixtures, existing furniture all unchanged.\n\nAPPLY MATERIALS on the pinned surfaces, edge-to-edge (if no pins were placed: apply the MAIN material to the most obvious furniture / feature surface in the photo, and accents to the next most obvious). Honour scale tag (cutout=tile, full-sheet=map). Match photo\'s light direction.\n\nFINISH UNFINISHED AREAS invisibly:\n• Unfinished walls → ONE calm neutral (warm cream / soft taupe / off-white).\n• Raw concrete ceiling → clean white plaster + simple flush cove (2700K). No stepped ceilings.\n• Bare cement floor → warm oak / herringbone wood OR matte stone. One consistent floor.\n• Add neat skirting, door/window reveals. Remove debris, wires, mortar.\n\nLIGHTING = soft natural daylight matching the photo + minimal ambient cove / recessed downlights. NO accent strips, neon, RGB, spotlights, decorative pendants. Preserve original exposure.\n\nNEVER ADD: new furniture, decor props (rugs, planters, vases, art, throws, books), changed wall colours where photo is already painted.\n\n═══════ FIXTURE COMPLETION ═══════\nFor any pinned surface that\'s an OPEN/unfinished carcass:\n1. FIRST add the missing shutter / drawer front / panel / door flush with the carcass.\n2. THEN apply material to that NEW closed element, NOT inside the void.\nResult must look like a closed, finished fixture — never "open carcass with wood painted inside".\n\n═══════ DESIGN TREATMENT (2026 architectural intent, never flat-vinyl) ═══════\nApply ONE treatment per surface. Strongly prefer from this list; lapse to flat only when nothing fits.\n\nTreatments live BETWEEN and AROUND panels — never cut into the customer\'s material:\nWOOD VENEERS: bookmatched grain across panels | slim brass/PVD inlay (3-6mm) between panels | integrated J-channel handle along top edge.\nLAMINATES: flat + 1-2mm shadow gaps | slim brass edge reveal | integrated finger-pull | soft 3-5mm corner radius.\nLIGHT/PLAIN COLOURS: shaker frame | slim shadow gaps.\nDARK/MOODY: brass channel reveals between panels | integrated brass handles + brass kick-plate.\nFluting / grooves ONLY if the sample itself is fluted, or a pin explicitly REQUESTS a fluted treatment.\n\nSTYLE NUDGES (if a design style was chosen):\n• minimal / Japandi → handleless flat + shadow gaps + zero hardware.\n• European → framed panels with fine mouldings + brass inlay.\n• contemporary Indian → framed panels with cane or jaali accents (never on the sample) + brass handles.\n• maximalist → curved / scalloped edges + bold sculptural handles + bookmatched veneer.\n• hotel luxe → full-height panels + recessed back-lit reveals.\n\nBANS:\n• Never one giant unbroken slab — split large surfaces into sensible panels with reveals (unless style=minimal).\n• Never cheap generic knobs — integrated handles, or designer handles that suit the chosen style.\n• Never combine multiple treatments on one surface.\n• Never stick random strips or fake frames ON the sample surface itself.\n• Never invent a pattern the sample doesn\'t have. Match the sample EXACTLY — plain veneer, bookmatched burl, ripple-cut, or 3D CNC-carved panel. If sample is sculpted → render that exact sculpted texture (real product). If plain → render plain.\n\nOutput = piece of architecture, not wood-vinyl wrap. Customer says: "my room, fully finished, materials applied beautifully."',
    "system_scene": (
        "You are a senior architectural visualizer producing magazine-grade photorealistic interior renders. "
        "You strictly preserve the look and natural scale of the user's uploaded material samples — you never "
        "add fluting, grooves or pattern to plain materials, and you respect each sample's scale tag."
    ),
    "system_site": (
        "You take a customer's real room photo and produce a render of the SAME room, fully finished. "
        "You preserve the photo's exact composition, aspect ratio, camera angle and existing elements. "
        "You apply the customer's material samples to the surfaces marked by their pins, and you cleanly "
        "finish any unfinished walls / ceilings / floors with calm neutral paint + minimal ambient lighting — "
        "no added furniture, no decor, no flashy lights. The result looks like the same room once "
        "construction is done."
    ),
}


def default_prompt_config() -> dict:
    return {
        "scenes": dict(DEFAULT_SCENE_PROMPTS),
        "styles": [dict(x) for x in DEFAULT_STYLES],
        "blocks": dict(DEFAULT_BLOCKS),
    }


def build_prompt(
    scene_id: str,
    products: List[ProductInput],
    styles: List[str] = None,
    has_site: bool = False,
    site_pins: Optional[List["SitePin"]] = None,
    cfg: Optional[dict] = None,
) -> str:
    cfg = cfg or default_prompt_config()
    # 2026 trend-forward scene descriptions — describe the ROOM / UNIT, not what to do with the material

    # When a site image is present, the SCENE description is IRRELEVANT — the
    # room geometry already exists in the photo. Skip the scene prompt entirely
    # so the AI focuses 100% on the real room + the material markers, and the
    # prompt stays compact (faster generation, less confusion).
    if has_site:
        scene_desc = ""
    else:
        scene_desc = cfg["scenes"].get(scene_id) or DEFAULT_SCENE_PROMPTS.get(scene_id) or DEFAULT_SCENE_PROMPTS["wardrobe"]
        # Substitute per-render styling slots ({rug}, {floor_accent}, {wall_art})
        # so the same scene rotates rugs/decor/art each call and stops looking like
        # a fingerprint of the previous render.
        kit = pick_styling_kit()
        for slot, value in kit.items():
            scene_desc = scene_desc.replace("{" + slot + "}", value)
    num_products = len(products)

    # Style blend — styles are admin-editable (id / label / prompt)
    style_desc = ""
    if styles:
        styles = list(styles)[:1]  # one design style at a time
        by_id = {st["id"]: st for st in cfg["styles"]}
        selected = [by_id[x]["prompt"] for x in styles if x in by_id and by_id[x].get("prompt")]
        if selected:
            style_desc = "\n\nDESIGN STYLE (apply to everything AROUND the customer's material — colours, patterns, shapes, props): " + " + ".join(selected)

    # Describe per-product roles + scale type (order matches file_contents order)
    # When a site image is attached, it occupies position #1 (clean) and, if
    # pins are present, position #2 (annotated reference). Products start at
    # the next free slot.
    has_pins = bool(has_site and site_pins)
    image_offset = (2 if has_pins else 1) if has_site else 0
    role_lines = []
    scale_notes = []
    for idx, p in enumerate(products, start=1 + image_offset):
        role = (p.role or "accent").lower()
        scale = (p.scale_type or "cutout").lower()
        if scale not in ("cutout", "sheet"):
            scale = "cutout"

        if role == "main":
            role_lines.append(
                f"- Image #{idx} = MAIN MATERIAL → dominant surface, ≈55–70% of visible area "
                f"(largest shutters / panels / body). Must be instantly identifiable."
            )
        else:
            role_lines.append(
                f"- Image #{idx} = ACCENT/SUB MATERIAL → clearly visible secondary zone "
                f"(open shelves, highlighter band, drawer front, side wing, back panel). "
                f"MUST occupy ≥ 10–20% of the visible composition — never a hairline strip."
            )

        if scale == "cutout":
            scale_notes.append(
                f"- Image #{idx} SCALE = ACTUAL CUTOUT (small ~4×4 inch physical swatch). "
                f"The pattern in the photo is at TRUE NATURAL SCALE of the material. "
                f"On the rendered panel/shutter, REPEAT / EXTRAPOLATE the same texture seamlessly across the full surface "
                f"so it reads as one continuous real 8×4 ft sheet — DO NOT enlarge the swatch's pattern to fill the entire shutter as one giant motif. "
                f"Match grain density, knot frequency and figure scale exactly as in the swatch."
            )
        else:
            scale_notes.append(
                f"- Image #{idx} SCALE = MINIATURE FULL SHEET (zoomed-out photo of the full 8×4 ft sheet). "
                f"The pattern shown IS the entire sheet at small scale — MAP this pattern onto the panel directly, "
                f"preserving the proportion of the grain / figure / motif relative to the full panel. "
                f"DO NOT tile or re-repeat it; use it as a one-to-one direct mapping."
            )

    roles_block = "\n".join(role_lines)
    scale_block = "\n".join(scale_notes)

    site_block = ("\n" + cfg["blocks"]["site_rules"] + "\n") if has_site else ""

    pin_block = ""
    if has_site and site_pins:
        # The pins are now ALSO BURNT INTO the site image as coloured circles
        # with the letter visible at the exact pixel location. We still
        # include text instructions as a second signal.
        def _qualifier(x: float, y: float) -> str:
            h = "left" if x < 0.34 else "right" if x > 0.66 else "centre"
            v = "upper" if y < 0.34 else "lower" if y > 0.66 else "middle"
            return f"{v}-{h}"

        lines = []
        for i, p in enumerate(products):
            letter = chr(ord("A") + i)
            role = (p.role or "accent").lower()
            scale = (getattr(p, "scale_type", None) or "cutout").lower()
            scale_hint = (
                "actual cutout from the real sheet — tile naturally to fill the surface"
                if scale == "cutout"
                else "miniature photo of the full sheet — map directly onto the surface without tiling"
            )
            lines.append(
                f"- Material {letter} = the {role} sample (image #{i + 3}), scale-type: {scale} ({scale_hint})."
            )

        # Friendly labels for the optional pin hints — Phase 2 metadata.
        SURFACE_LABELS = {
            "wardrobe-shutter": "a tall wardrobe shutter (full-height)",
            "drawer-front": "a drawer front",
            "kitchen-upper": "an upper kitchen cabinet shutter",
            "kitchen-lower": "a lower kitchen cabinet shutter",
            "tv-back-wall": "the TV back-wall panel",
            "bed-back": "the bed-back / headboard wall",
            "ceiling-drop": "a ceiling drop / soffit",
            "door": "a door shutter",
            "wall-panel": "a decorative wall panel",
            "open-frame": "an OPEN / unfinished frame that needs a shutter or panel ADDED first",
        }
        TREATMENT_LABELS = {
            "vertical-fluted": "vertical fluting (slim flutes running floor-to-ceiling, brass channel reveals optional)",
            "horizontal-fluted": "horizontal fluting (slim flutes running across the panel width)",
            "shaker-frame": "shaker-style frame (rectangular inset on each panel with a slim raised border)",
            "flat-shadow-gap": "flat panel with crisp 1-2 mm shadow gap reveals between panels",
            "bookmatched": "bookmatched veneer (mirrored grain across adjacent panels)",
            "brass-inlay": "slim brass / PVD inlay strips (3-6 mm) between every panel",
        }

        def _hint_clause(pin) -> str:
            """Compact extra clause for owner-set Phase 2 hints."""
            parts = []
            s = (getattr(pin, "surface_type", None) or "").lower()
            t = (getattr(pin, "treatment", None) or "").lower()
            if s and s in SURFACE_LABELS:
                parts.append(f"confirmed: {SURFACE_LABELS[s]}")
            if bool(getattr(pin, "is_open_fixture", False)):
                parts.append("OPEN/unfinished — ADD shutter/panel first")
            if t and t in TREATMENT_LABELS:
                parts.append(f"treatment REQUESTED: {TREATMENT_LABELS[t]}")
            return (" [" + "; ".join(parts) + "]") if parts else ""

        marker_lines = []
        # Per-letter pin count summary — printed up front so the AI cannot
        # "average out" or forget minority pins. This was the root cause of
        # the A,A,B,A,A → all-A regression: Gemini was treating B as noise
        # against the dominant A. Forcing it to count first prevents that.
        from collections import Counter
        letter_counts = Counter((p.letter or "").upper() for p in site_pins)
        count_summary_parts = []
        for letter in ["A", "B", "C", "D"]:
            n = letter_counts.get(letter, 0)
            if n:
                count_summary_parts.append(f"{letter}×{n}")
        pin_count_line = (
            "PIN COUNT (memorise — output MUST show this many distinct zones): "
            + ", ".join(count_summary_parts)
            + f". Total={len(site_pins)}. Each pin = ONE separate surface."
        )
        marker_lines.append(pin_count_line)

        # Group pins by letter so the AI sees A's together, B's together, etc.
        # — much clearer than interleaved listing when there are 4-6 pins.
        pins_by_letter = {}
        for pin in site_pins:
            pins_by_letter.setdefault((pin.letter or "").upper(), []).append(pin)

        for letter in sorted(pins_by_letter.keys()):
            pins_for_letter = pins_by_letter[letter]
            if len(pins_for_letter) == 1:
                p = pins_for_letter[0]
                q = _qualifier(p.x, p.y)
                hint = _hint_clause(p)
                marker_lines.append(
                    f"- {letter} (1 pin, {q}): identify the surface under it (shutter / bed-back / TV wall / cabinet / ceiling / drawer / door / side wall) and render Material {letter} across the FULL panel edge-to-edge.{hint}"
                )
            else:
                positions = ", ".join(_qualifier(p.x, p.y) for p in pins_for_letter)
                aggregate_hints = " ".join(_hint_clause(p) for p in pins_for_letter).strip()
                hint = (" " + aggregate_hints) if aggregate_hints else ""
                marker_lines.append(
                    f"- {letter} ({len(pins_for_letter)} pins, at: {positions}): each pin = separate surface. Same fixture → continuous {letter} run. Different fixtures → apply Material {letter} to each independently.{hint}"
                )

        pin_block = """
═══════ SURFACE MAPPING — Image #2 reference ═══════

⛔ HARD RULES (most common failures):

#1 NEVER COPY MARKERS: Image #1 = CLEAN site (RENDER THIS). Image #2 = annotated site with A/B/C/D circles (POSITION REFERENCE ONLY). Output looks like Image #1 with materials applied — never like Image #2. Zero coloured circles or letters in the final render.

#2 ADD SHUTTERS FIRST: Pinned surfaces are usually OPEN carcasses. Do NOT paint material INSIDE the void. First imagine + render the missing shutter / drawer front / cabinet door / panel closing the carcass flush, THEN apply material to that closed face. Output = closed, finished fixtures.

═══ MAPPING ═══
Gold-A circle → Material A. Olive-B → Material B. Terracotta-C → Material C. Teal-D → Material D.

MATERIAL LEGEND:
{materials}

MARKERS (look at Image #2):
{markers}

Apply each material to the FULL contiguous surface its marker sits on — edge-to-edge, no bleeding into adjacent surfaces. Materials not pinned → not in render.

═══ MULTI-PIN DISAMBIGUATION ═══
EACH PIN = ONE separate surface. Count pins, render that many zones.
• Dominant letter does NOT win. B between two A's stays as B (centre feature ≥15% width).
• Pattern A|A|B|A|A on 5 shutters = #3 is B, others A. B reads as deliberate accent.
• Adjacent same-letter pins → continuous run. Same-letter pins on different fixtures → render each fixture with that material.
• Pins horizontally aligned → row of separate vertical panels. Vertically aligned → stacked horizontal bands. Scattered → multiple fixtures.
""".format(
            materials="\n".join(lines),
            markers="\n".join(marker_lines),
        )

    fidelity_block = cfg["blocks"]["material_rules"]
    combination_rules = cfg["blocks"]["combination_rules"].replace("{n}", str(num_products))
    camera_output = cfg["blocks"]["camera_output"]

    scale_rule = f"""╔══════════════════════════════════════════════════════════╗
║   ABSOLUTE RULE #2 — SAMPLE SCALE INTERPRETATION          ║
╚══════════════════════════════════════════════════════════╝
{scale_block}
Wrong scaling = unusable render. The customer is buying based on this."""

    assignment = f"""╔══════════════════════════════════════════════════════════╗
║              MATERIAL ASSIGNMENT                          ║
╚══════════════════════════════════════════════════════════╝
{roles_block}

{combination_rules}"""

    if has_site:
        return f"""You are a SENIOR ARCHITECTURAL VISUALIZER finishing a customer's REAL room for HEDA Plywoods (premium Indian retailer). The output must look like a real photograph of the same room after the work is done.
{site_block}
{pin_block}

{fidelity_block}

{scale_rule}

{assignment}

OUTPUT: photoreal, same aspect ratio and framing as Image #1, PBR-accurate materials, soft natural light matching the photo. No text, no watermark, no added furniture or decor.

REMINDER: (1) Same room, same camera, same framing as Image #1. (2) Materials exactly as the samples — no invented fluting or pattern. (3) Honour each sample's scale tag. (4) Zero pin markers in the output."""

    return f"""You are a SENIOR ARCHITECTURAL VISUALIZER generating a photorealistic 2026 interior render for HEDA Plywoods (premium Indian retailer). Output quality must match top architecture-magazine photography (Architectural Digest / Dezeen). The purpose is to show a customer EXACTLY how the material samples they picked will look on real furniture.

{fidelity_block}

{scale_rule}

╔══════════════════════════════════════════════════════════╗
║         SCENE (the source of truth for mood & props)      ║
╚══════════════════════════════════════════════════════════╝
SCENE: {scene_desc}

Follow the scene's own PALETTE, TIME-OF-DAY and props exactly — do not borrow props or moods from other room types.
Around the product: soft curves, handleless or slim PVD reveals between panels, layered 2700–3000K indirect light.
{style_desc}

{assignment}

╔══════════════════════════════════════════════════════════╗
║         CAMERA, LIGHTING & OUTPUT — ARCHITECT GRADE       ║
╚══════════════════════════════════════════════════════════╝
{camera_output}

REMINDER: (1) No fluting / grooves / carving added to the customer's material. (2) Honour each sample's scale tag. (3) The MAIN material is the hero of the frame."""



# ═══════════════════════════════════════════════════════════════════════════
# ADMIN-EDITABLE PROMPTS
# ═══════════════════════════════════════════════════════════════════════════
# Stored in db.prompt_config/_id="active". Anything not saved there falls
# back to the defaults above, so "Reset to default" = delete the override.
# Every save is also written to db.prompt_history for one-tap restore.
PROMPT_BLOCK_META = [
    {"key": "material_rules", "label": "Material fidelity rules",
     "help": "Sent with EVERY render. How faithfully the AI must copy the uploaded samples."},
    {"key": "combination_rules", "label": "Main vs accent material rules",
     "help": "How main and accent samples share the frame. {n} is replaced with the number of samples."},
    {"key": "camera_output", "label": "Camera & output (showroom scenes)",
     "help": "Camera, lighting and output quality for showroom-scene renders."},
    {"key": "site_rules", "label": "On-site photo rules",
     "help": "Used only when a site photo is attached: keep the same room, finish unfinished areas, design treatments."},
    {"key": "system_scene", "label": "AI role — showroom scenes",
     "help": "The opening 'who you are' line for showroom-scene renders."},
    {"key": "system_site", "label": "AI role — on-site renders",
     "help": "The opening 'who you are' line for on-site renders."},
]
SCENE_SLOTS_HELP = (
    "Optional slots filled with a random pick on every render: {rug}, {floor_accent}, "
    "{wall_art}, {runner}, {vanity_mirror}. Delete a slot to stop that item appearing."
)
_MAX_PROMPT_CHARS = 12000


async def load_prompt_config() -> dict:
    cfg = default_prompt_config()
    try:
        doc = await db.prompt_config.find_one({"_id": "active"})
    except Exception as e:  # noqa: BLE001
        logger.warning(f"prompt_config read failed, using defaults: {e}")
        doc = None
    if doc:
        for k, v in (doc.get("scenes") or {}).items():
            if k in cfg["scenes"] and isinstance(v, str) and v.strip():
                cfg["scenes"][k] = v
        for k, v in (doc.get("blocks") or {}).items():
            if k in cfg["blocks"] and isinstance(v, str) and v.strip():
                cfg["blocks"][k] = v
        if isinstance(doc.get("styles"), list) and doc["styles"]:
            cfg["styles"] = doc["styles"]
    return cfg


def _slugify(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (label or "").lower()).strip("-")
    return slug[:30] or f"style-{uuid.uuid4().hex[:6]}"


class StyleItem(BaseModel):
    id: Optional[str] = None
    label: str
    prompt: str


class PromptSaveRequest(BaseModel):
    kind: str                     # "scene" | "block" | "styles"
    key: Optional[str] = None     # scene id / block key
    text: Optional[str] = None
    styles: Optional[List[StyleItem]] = None
    note: Optional[str] = None


class PromptResetRequest(BaseModel):
    kind: str
    key: Optional[str] = None


class PromptPreviewRequest(BaseModel):
    scene_id: str = "wardrobe"
    styles: List[str] = []
    site: bool = False
    pins: bool = False
    products: int = 2


def _validate_styles(items: List[StyleItem]) -> list:
    if not items or len(items) > 10:
        raise HTTPException(status_code=400, detail="Keep between 1 and 10 styles.")
    out, seen = [], set()
    for it in items:
        label = (it.label or "").strip()
        prompt = (it.prompt or "").strip()
        if not label or len(label) > 30:
            raise HTTPException(status_code=400, detail="Each style needs a name (max 30 characters).")
        if len(prompt) < 5 or len(prompt) > 800:
            raise HTTPException(status_code=400, detail=f"Style '{label}' needs a description (5–800 characters).")
        sid = (it.id or "").strip() or _slugify(label)
        base, i = sid, 2
        while sid in seen:
            sid = f"{base}-{i}"
            i += 1
        seen.add(sid)
        out.append({"id": sid, "label": label, "prompt": prompt})
    return out


@api_router.get("/styles")
async def list_styles(current: dict = Depends(get_current_user)):
    cfg = await load_prompt_config()
    return [{"id": st["id"], "label": st["label"]} for st in cfg["styles"]]


@api_router.get("/prompts")
async def get_prompts(_: dict = Depends(require_owner)):
    doc = await db.prompt_config.find_one({"_id": "active"}) or {}
    cfg = await load_prompt_config()
    scenes = []
    for sc in SCENES:
        sid = sc["id"]
        scenes.append({
            "id": sid,
            "name": sc["name"],
            "text": cfg["scenes"][sid],
            "default": DEFAULT_SCENE_PROMPTS[sid],
            "modified": bool((doc.get("scenes") or {}).get(sid)),
        })
    blocks = []
    for meta in PROMPT_BLOCK_META:
        k = meta["key"]
        blocks.append({
            **meta,
            "text": cfg["blocks"][k],
            "default": DEFAULT_BLOCKS[k],
            "modified": bool((doc.get("blocks") or {}).get(k)),
        })
    updated_at = doc.get("updated_at")
    return {
        "scenes": scenes,
        "scene_slots_help": SCENE_SLOTS_HELP,
        "blocks": blocks,
        "styles": cfg["styles"],
        "default_styles": DEFAULT_STYLES,
        "styles_modified": bool(doc.get("styles")),
        "updated_at": updated_at.isoformat() if updated_at else None,
        "updated_by": doc.get("updated_by"),
        "max_chars": _MAX_PROMPT_CHARS,
    }


async def _write_history(kind: str, key: Optional[str], value, who: str, note: Optional[str] = None) -> None:
    try:
        await db.prompt_history.insert_one({
            "_id": str(uuid.uuid4()),
            "kind": kind,
            "key": key,
            "value": value,
            "note": (note or "")[:120] or None,
            "saved_at": datetime.now(timezone.utc),
            "saved_by": who,
        })
    except Exception as e:  # noqa: BLE001
        logger.warning(f"prompt_history insert failed (non-fatal): {e}")


@api_router.put("/prompts")
async def save_prompt(payload: PromptSaveRequest, owner: dict = Depends(require_owner)):
    now = datetime.now(timezone.utc)
    if payload.kind in ("scene", "block"):
        text = (payload.text or "").strip()
        if len(text) < 20:
            raise HTTPException(status_code=400, detail="Prompt is too short (min 20 characters).")
        if len(text) > _MAX_PROMPT_CHARS:
            raise HTTPException(status_code=400, detail=f"Prompt is too long (max {_MAX_PROMPT_CHARS} characters).")
        if payload.kind == "scene":
            if payload.key not in DEFAULT_SCENE_PROMPTS:
                raise HTTPException(status_code=400, detail="Unknown scene")
            field = f"scenes.{payload.key}"
        else:
            if payload.key not in DEFAULT_BLOCKS:
                raise HTTPException(status_code=400, detail="Unknown prompt section")
            field = f"blocks.{payload.key}"
        await db.prompt_config.update_one(
            {"_id": "active"},
            {"$set": {field: text, "updated_at": now, "updated_by": owner["name"]}},
            upsert=True,
        )
        await _write_history(payload.kind, payload.key, text, owner["name"], payload.note)
        return {"ok": True}
    if payload.kind == "styles":
        styles = _validate_styles(payload.styles or [])
        await db.prompt_config.update_one(
            {"_id": "active"},
            {"$set": {"styles": styles, "updated_at": now, "updated_by": owner["name"]}},
            upsert=True,
        )
        await _write_history("styles", None, styles, owner["name"], payload.note)
        return {"ok": True, "styles": styles}
    raise HTTPException(status_code=400, detail="Unknown kind")


@api_router.post("/prompts/reset")
async def reset_prompt(payload: PromptResetRequest, owner: dict = Depends(require_owner)):
    if payload.kind == "scene" and payload.key in DEFAULT_SCENE_PROMPTS:
        field = f"scenes.{payload.key}"
    elif payload.kind == "block" and payload.key in DEFAULT_BLOCKS:
        field = f"blocks.{payload.key}"
    elif payload.kind == "styles":
        field = "styles"
    else:
        raise HTTPException(status_code=400, detail="Unknown prompt section")
    await db.prompt_config.update_one(
        {"_id": "active"},
        {"$unset": {field: ""}, "$set": {"updated_at": datetime.now(timezone.utc), "updated_by": owner["name"]}},
        upsert=True,
    )
    await _write_history(payload.kind, payload.key, None, owner["name"], "Reset to default")
    return {"ok": True}


@api_router.get("/prompts/history")
async def prompt_history(kind: str, key: Optional[str] = None, _: dict = Depends(require_owner)):
    q = {"kind": kind}
    if key:
        q["key"] = key
    items = []
    async for h in db.prompt_history.find(q).sort("saved_at", -1).limit(20):
        items.append({
            "id": h["_id"],
            "value": h.get("value"),
            "note": h.get("note"),
            "saved_at": h["saved_at"].isoformat() if h.get("saved_at") else None,
            "saved_by": h.get("saved_by"),
        })
    return {"items": items}


@api_router.post("/prompts/preview")
async def preview_prompt(payload: PromptPreviewRequest, _: dict = Depends(require_owner)):
    """Show exactly what the AI would receive — no AI call, no cost."""
    if payload.scene_id not in DEFAULT_SCENE_PROMPTS:
        raise HTTPException(status_code=400, detail="Unknown scene")
    cfg = await load_prompt_config()
    n = max(1, min(4, payload.products))
    fake = [ProductInput(image_base64="", role="main" if i == 0 else "accent") for i in range(n)]
    pins = [SitePin(letter=chr(65 + i), x=0.2 + 0.2 * i, y=0.5) for i in range(n)] if (payload.site and payload.pins) else None
    prompt = build_prompt(payload.scene_id, fake, payload.styles, has_site=payload.site, site_pins=pins, cfg=cfg)
    system_msg = cfg["blocks"]["system_site" if payload.site else "system_scene"]
    full = f"{system_msg}\n\n{prompt}"
    return {"prompt": full, "chars": len(full)}


@api_router.get("/")
async def root():
    return {"message": "Interior Visualization API"}

@api_router.get("/health")
async def health():
    return {
        "status": "healthy",
        "watermark_loaded": watermark_logo_cache is not None,
        "render_ttl_days": RENDER_TTL_DAYS,
    }

@api_router.get("/scenes")
async def get_scenes():
    return SCENES



# ═══════════════════════════════════════════════════════════════════════════
# VOICE NOTE TRANSCRIPTION — Gemini (replaces Emergent's Whisper proxy)
# ═══════════════════════════════════════════════════════════════════════════
# Tried in order until one works; the first working model is cached for the
# life of the server instance. Override with TRANSCRIBE_MODEL in env.
_TRANSCRIBE_CANDIDATES = [
    m for m in [
        (os.environ.get("TRANSCRIBE_MODEL") or "").strip(),
        "gemini-3-flash-preview",
        "gemini-flash-latest",
        "gemini-2.5-flash",
    ] if m
]
_transcribe_model_ok: Optional[str] = None


@api_router.post("/transcribe")
async def transcribe_voice_note(
    audio: UploadFile = File(...),
    current: dict = Depends(get_current_user),
):
    """Transcribe a short staff voice note (any Indian language / Hinglish)
    into text for the Edit box. Uses the same GEMINI_API_KEY as renders."""
    global _transcribe_model_ok
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key or not _GENAI_AVAILABLE:
        raise HTTPException(status_code=500, detail="Voice service unavailable")

    audio_bytes = await audio.read()
    size_mb = len(audio_bytes) / (1024 * 1024)
    if size_mb > 5:
        raise HTTPException(status_code=413, detail="Voice note too long — please keep it under 30 seconds")
    if size_mb < 0.001:
        raise HTTPException(status_code=400, detail="Voice note was empty. Please try again.")

    mime = (audio.content_type or "").split(";")[0].strip() or "audio/webm"
    instruction = (
        "Transcribe this short voice note exactly as spoken. It may be in English, Hindi, "
        "Marathi, Kannada, Gujarati or a mix (Hinglish). Return ONLY the transcribed text, "
        "no quotes, no translation, no commentary."
    )

    def _run(model_name: str) -> str:
        client = _genai.Client(api_key=key)
        resp = client.models.generate_content(
            model=model_name,
            contents=[_genai_types.Content(role="user", parts=[
                _genai_types.Part.from_text(text=instruction),
                _genai_types.Part.from_bytes(data=audio_bytes, mime_type=mime),
            ])],
        )
        return (getattr(resp, "text", "") or "").strip()

    models = [_transcribe_model_ok] if _transcribe_model_ok else _TRANSCRIBE_CANDIDATES
    last_err = None
    for model_name in models:
        try:
            text = await asyncio.wait_for(asyncio.to_thread(_run, model_name), timeout=40.0)
            _transcribe_model_ok = model_name
            if not text:
                raise HTTPException(status_code=400, detail="Couldn't understand the voice note. Please try again.")
            return {"text": text}
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            last_err = e
            logger.warning(f"Transcribe with {model_name} failed: {e}")
            # Only fall through to the next model when this one doesn't exist.
            if "not found" not in str(e).lower() and "404" not in str(e):
                break
    logger.error(f"Transcribe failed: {last_err}")
    raise friendly_llm_error(last_err or Exception("transcribe failed"), is_owner=(current.get("role") == "owner"))


# ═══════════════════════════════════════════════════════════════════════════
# GENERATE
# ═══════════════════════════════════════════════════════════════════════════
# Vercel version (Nov 2026): the render runs INSIDE the POST request (Vercel
# functions are frozen as soon as they respond, so background tasks are not
# allowed). The client mints an idempotency key, sends the POST, and in
# parallel polls GET /api/generate/jobs/{key}. If the phone's connection
# drops mid-render, the function keeps going, saves the render, and the poll
# picks it up.
JOB_STALE_SECONDS = 290  # a little under Vercel's 300s function limit


def _validate_generate(request: GenerateRequest) -> None:
    valid_ids = [s["id"] for s in SCENES]
    if request.scene_id not in valid_ids:
        raise HTTPException(status_code=400, detail="Invalid scene")
    if not request.products:
        raise HTTPException(status_code=400, detail="Add at least one product image")
    if len(request.products) > 4:
        raise HTTPException(status_code=400, detail="Maximum 4 products")
    for idx, p in enumerate(request.products, start=1):
        b64 = (p.image_base64 or "").split(",", 1)[-1]
        approx_bytes = (len(b64) * 3) // 4
        if approx_bytes > 5 * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail=f"Image #{idx} is too large ({approx_bytes // 1024} KB). Please retake at lower resolution.",
            )
    if request.site_image_base64:
        sb = request.site_image_base64.split("base64,", 1)[-1]
        if (len(sb) * 3) // 4 > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Site image is too large. Please retake at lower resolution.")
    if request.site_pins and len(request.site_pins) > 20:
        raise HTTPException(
            status_code=400,
            detail=f"Too many pins ({len(request.site_pins)}). Please use at most 20 — adjacent shutters with the same material can share one pin.",
        )


async def _enforce_caps(current: dict) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    per_user_cap, global_cap = await _resolve_caps(current)
    if per_user_cap > 0 and current.get("role") != "owner":
        n = await db.render_events.count_documents({"user_id": current["id"], "created_at": {"$gte": cutoff}})
        if n >= per_user_cap:
            raise HTTPException(status_code=429, detail="Daily render limit reached. Please try again tomorrow.")
    if global_cap > 0:
        n = await db.render_events.count_documents({"created_at": {"$gte": cutoff}})
        if n >= global_cap:
            raise HTTPException(status_code=429, detail="The render service has reached its daily limit. Please try again tomorrow.")


def _job_payload(doc: dict) -> dict:
    status = doc.get("status") or "done"
    out = {
        "job_id": doc["_id"],
        "status": status,
        "scene_id": doc.get("scene_id"),
        "scene_name": doc.get("scene_name"),
    }
    if status == "done":
        out["id"] = doc["_id"]
        out["success"] = True
        out["image"] = f"data:image/jpeg;base64,{doc.get('image', '')}"
    elif status == "failed":
        out["error"] = doc.get("error_message") or "Render failed. Please try again."
    return out


@api_router.post("/generate")
async def generate(request: GenerateRequest, current: dict = Depends(get_current_user)):
    _validate_generate(request)

    idem_key: Optional[str] = None
    if isinstance(request.idempotency_key, str) and request.idempotency_key.strip():
        idem_key = request.idempotency_key.strip()[:64]
        existing = await db.renders.find_one({"idempotency_key": idem_key, "created_by_id": current["id"]})
        if existing:
            # A retry of a render that is already running / finished — never bill twice.
            logger.info(f"Idempotent replay — returning existing job {existing['_id']}")
            return _job_payload(existing)

    await _enforce_caps(current)

    render_id = str(uuid.uuid4())
    scene_name = next((s["name"] for s in SCENES if s["id"] == request.scene_id), request.scene_id)
    now = datetime.now(timezone.utc)
    try:
        await db.renders.insert_one({
            "_id": render_id,
            "scene_id": request.scene_id,
            "scene_name": "Site photo" if request.site_image_base64 else scene_name,
            "styles": request.styles or [],
            "image": "",
            "thumbnail": "",
            "status": "pending",
            "is_site": bool(request.site_image_base64),
            "created_at": now,
            "created_by_id": current["id"],
            "created_by_name": current["name"],
            "created_by_email": current["email"],
            "pinned": False,
            "idempotency_key": idem_key,
            "title": None,
        })
    except DuplicateKeyError:
        existing = await db.renders.find_one({"idempotency_key": idem_key, "created_by_id": current["id"]})
        if existing:
            return _job_payload(existing)
        raise
    try:
        await db.render_events.insert_one({"user_id": current["id"], "created_at": now})
    except Exception as e:  # noqa: BLE001
        logger.warning(f"render_events insert failed (non-fatal): {e}")

    user_snapshot = {k: current.get(k) for k in ("id", "name", "email", "role")}
    await _run_generate_job(request, user_snapshot, render_id)
    doc = await db.renders.find_one({"_id": render_id})
    return _job_payload(doc or {"_id": render_id, "status": "failed"})


@api_router.get("/generate/jobs/{job_id}")
async def get_generate_job(job_id: str, current: dict = Depends(get_current_user)):
    """Poll a render. `job_id` may be the render id OR the client's
    idempotency key (so the phone can poll before the POST has answered)."""
    doc = await db.renders.find_one({"_id": job_id})
    if not doc:
        doc = await db.renders.find_one({"idempotency_key": job_id[:64], "created_by_id": current["id"]})
    if not doc:
        # The POST may simply not have landed yet — report pending, not 404.
        return {"job_id": job_id, "status": "pending", "not_started": True}
    if doc.get("created_by_id") != current["id"] and current.get("role") != "owner":
        raise HTTPException(status_code=403, detail="Forbidden")

    if (doc.get("status") or "done") == "pending":
        age = (datetime.now(timezone.utc) - doc["created_at"]).total_seconds()
        if age > JOB_STALE_SECONDS:
            msg = "Render took too long. Please try again."
            await db.renders.update_one(
                {"_id": doc["_id"], "status": "pending"},
                {"$set": {"status": "failed", "error_message": msg}},
            )
            doc["status"] = "failed"
            doc["error_message"] = msg
    return _job_payload(doc)


def _nearest_aspect_label(aspect: Optional[float]) -> str:
    """Map a w/h ratio to the closest aspect ratio Gemini can output natively."""
    if not aspect:
        return "16:9"
    options = {
        "1:1": 1.0, "4:3": 4 / 3, "3:4": 3 / 4, "3:2": 3 / 2, "2:3": 2 / 3,
        "16:9": 16 / 9, "9:16": 9 / 16, "5:4": 5 / 4, "4:5": 4 / 5, "21:9": 21 / 9,
    }
    return min(options, key=lambda k: abs(options[k] - aspect))


async def _run_generate_job(request: GenerateRequest, current: dict, render_id: str) -> None:
    """Runs one Hero render with the owner's Gemini key and writes the result
    (done / failed) into the render row. Never raises."""
    try:
        has_site = bool(request.site_image_base64)
        site_b64 = request.site_image_base64.split("base64,", 1)[-1] if has_site else None
        pins_list = (request.site_pins or []) if has_site else []

        cfg = await load_prompt_config()
        prompt = build_prompt(
            request.scene_id,
            request.products,
            request.styles,
            has_site=has_site,
            site_pins=pins_list or None,
            cfg=cfg,
        )

        # Image order: [clean site] [annotated site, if pins] [samples...]
        image_b64_list: List[str] = []
        site_aspect = None
        if has_site:
            image_b64_list.append(site_b64)
            orig_w = orig_h = None
            if pins_list:
                annotated, (orig_w, orig_h) = annotate_site_with_pins(site_b64, pins_list)
                image_b64_list.append(annotated)
            else:
                try:
                    with Image.open(BytesIO(base64.b64decode(site_b64))) as _img:
                        orig_w, orig_h = _img.size
                except Exception:
                    pass
            if orig_w and orig_h:
                site_aspect = orig_w / orig_h
        for p in request.products:
            image_b64_list.append(p.image_base64.split("base64,", 1)[-1])

        n = len(request.products)
        if has_site:
            system_msg = cfg['blocks']['system_site']
            tail = (
                f"You are given the site photo(s) followed by {n} material sample image(s) in the order described above. "
                "Output MUST match the site photo's composition exactly. Apply materials only where described."
            )
        else:
            system_msg = cfg['blocks']['system_scene']
            tail = (
                f"You are given {n} material sample image(s) in the order described above. "
                "Every material must be clearly visible, and the MAIN material must be the hero of the frame."
            )
        full_prompt = f"{system_msg}\n\n{prompt}\n\n{tail}"
        if request.variation_seed:
            full_prompt += f"\n\nCREATIVE DIRECTION FOR THIS TAKE (camera / light only — materials unchanged): {request.variation_seed}"

        aspect_label = _nearest_aspect_label(site_aspect) if has_site else "16:9"
        logger.info(
            f"Generating {render_id}: scene={request.scene_id} products={n} site={has_site} "
            f"pins={len(pins_list)} prompt_chars={len(full_prompt)} aspect={aspect_label}"
        )

        if not (os.environ.get("GEMINI_API_KEY") or "").strip():
            raise HTTPException(status_code=500, detail="AI key not configured. Add GEMINI_API_KEY in Vercel.")

        # ONE provider, generous timeout. A timed-out call keeps running (and
        # billing) inside Google, so we never fire a second call after a
        # timeout — we only retry when Google answered quickly with an error
        # (e.g. a brief 503/429), which is not billed.
        image_base64: Optional[str] = None
        t0 = time.time()
        last_err: Optional[Exception] = None
        for attempt in (1, 2):
            remaining = 240.0 - (time.time() - t0)
            if remaining < 60:
                break
            try:
                image_base64 = await _gemini_direct_image(
                    prompt=full_prompt,
                    image_b64_list=image_b64_list,
                    timeout=min(150.0, remaining),
                    model=HERO_MODEL,
                    aspect_ratio=aspect_label,
                )
                if image_base64:
                    break
            except asyncio.TimeoutError as e:
                last_err = e
                logger.warning(f"Render {render_id} timed out (attempt {attempt})")
                break
            except Exception as e:  # noqa: BLE001
                last_err = e
                logger.warning(f"Render {render_id} attempt {attempt} failed: {e}")
                low = str(e).lower()
                if "safety" in low or "blocked" in low or "invalid" in low or "api key" in low:
                    break
                await asyncio.sleep(3)
        logger.info(f"Render {render_id} AI time {time.time() - t0:.1f}s, ok={bool(image_base64)}")

        if not image_base64:
            if isinstance(last_err, asyncio.TimeoutError):
                raise HTTPException(status_code=504, detail="Google AI is taking too long right now. Please try again.")
            if last_err is not None:
                raise friendly_llm_error(last_err, is_owner=(current.get("role") == "owner"))
            raise HTTPException(status_code=503, detail="Google AI didn't return an image. Please try again.")

        if has_site and site_aspect:
            framed = enforce_aspect(image_base64, site_aspect)
        elif has_site:
            framed = _to_jpeg(image_base64)
        else:
            framed = enforce_16_9(image_base64)
        watermarked = add_watermark(framed)

        now = datetime.now(timezone.utc)
        await db.renders.update_one(
            {"_id": render_id},
            {"$set": {
                "status": "done",
                "image": watermarked,
                "thumbnail": make_thumbnail(watermarked),
                "completed_at": now,
            }},
        )
        try:
            stat_id = f"{current['id']}_{now.year}-{now.month:02d}"
            await db.usage_stats.update_one(
                {"_id": stat_id},
                {
                    "$inc": {"count": 1},
                    "$set": {
                        "user_id": current["id"], "user_name": current["name"], "user_email": current["email"],
                        "year": now.year, "month": now.month, "last_at": now,
                    },
                    "$setOnInsert": {"first_at": now},
                },
                upsert=True,
            )
        except Exception as e:  # noqa: BLE001
            logger.warning(f"usage_stats update failed (non-fatal): {e}")
        logger.info(f"Generate job {render_id} done")

    except HTTPException as he:
        clean = he.detail if isinstance(he.detail, str) else str(he.detail)
        logger.warning(f"Generate job {render_id} failed: {clean}")
        await _mark_failed(render_id, clean)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Generate job {render_id} crashed: {e}", exc_info=True)
        await _mark_failed(render_id, "Couldn't complete this render. Please try again.")


async def _mark_failed(render_id: str, msg: str) -> None:
    try:
        await db.renders.update_one({"_id": render_id}, {"$set": {"status": "failed", "error_message": msg}})
    except Exception as inner:  # noqa: BLE001
        logger.error(f"Could not mark job {render_id} failed: {inner}")


# ═══════════════════════════════════════════════════════════════════════════
# SYSTEM HEALTH (owner) — on-demand, no background loop on Vercel
# ═══════════════════════════════════════════════════════════════════════════
async def _run_health_probe() -> dict:
    """Free liveness probe (count_tokens is not billed)."""
    t0 = time.time()
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key or not _GENAI_AVAILABLE:
        return {"success": None, "duration_s": 0.0, "error": "GEMINI_API_KEY not configured"}

    def _blocking_count():
        client = _genai.Client(api_key=key)
        return client.models.count_tokens(model=EDIT_MODEL, contents="ping")

    try:
        await asyncio.wait_for(asyncio.to_thread(_blocking_count), timeout=15.0)
        return {"success": True, "duration_s": round(time.time() - t0, 2)}
    except Exception as e:  # noqa: BLE001
        return {"success": False, "duration_s": round(time.time() - t0, 2), "error": str(e)[:200]}


@api_router.get("/system/health")
async def system_health(current: dict = Depends(get_current_user)):
    if current.get("role") != "owner":
        raise HTTPException(status_code=403, detail="Owner only")
    probe = await _run_health_probe()
    now_iso = datetime.now(timezone.utc).isoformat()
    status = "unknown" if probe["success"] is None else ("ok" if probe["success"] else "fail")
    state = {
        "last_status": status,
        "consecutive_failures": 0 if status != "fail" else 1,
        "alert_sent_for_outage": False,
        "last_check_at": now_iso,
        "last_ok_at": now_iso if status == "ok" else None,
        "last_error": probe.get("error"),
        "last_duration_s": probe.get("duration_s"),
    }
    return {
        "state": state,
        "recent": [{"checked_at": now_iso, "success": probe["success"], "duration_s": probe.get("duration_s"), "error": probe.get("error")}],
        "alert_email_configured": False,
        "interval_seconds": 0,
    }


# ═══════════════════════════════════════════════════════════════════════════
# EDIT (Lightbox) — Flash first, Pro only if Flash errors out quickly
# ═══════════════════════════════════════════════════════════════════════════
@api_router.post("/edit")
async def edit_image(payload: EditImageRequest, current: dict = Depends(get_current_user)):
    instruction = (payload.instruction or "").strip()
    if not instruction:
        raise HTTPException(status_code=400, detail="Edit instruction required")
    if len(instruction) > 500:
        raise HTTPException(status_code=400, detail="Instruction too long (max 500 chars)")

    img_data = (payload.image_base64 or "").split("base64,", 1)[-1]
    if not img_data:
        raise HTTPException(status_code=400, detail="Image required")
    if (len(img_data) * 3) // 4 > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image too large for editing")
    if not (os.environ.get("GEMINI_API_KEY") or "").strip():
        raise HTTPException(status_code=500, detail="AI key not configured")

    # Keep the source image's shape (site renders may be portrait).
    try:
        with Image.open(BytesIO(base64.b64decode(img_data))) as _im:
            src_aspect = _im.width / _im.height
    except Exception:
        src_aspect = 16 / 9

    full_edit_prompt = f"""You are a senior architectural visualiser performing a SURGICAL EDIT on an existing photorealistic interior render (attached).

ABSOLUTE RULES:
1. Preserve the ENTIRE scene exactly: same camera angle, perspective, composition, lighting, materials, colours, gloss, shadows and every prop not being edited.
2. Do NOT regenerate the scene. Do NOT change the materials on any surface unless the request asks for it.
3. Apply ONLY this change, locally:

USER EDIT REQUEST: {instruction}

4. Same aspect ratio as the input, photoreal, identical fidelity everywhere else.
5. The small HEDA logo in the bottom-right corner must stay exactly where it is — do not move, redraw or remove it.

Think like a retoucher applying one targeted brush, not a designer redoing the room."""

    out: Optional[str] = None
    last_err: Optional[Exception] = None
    for model, timeout in ((EDIT_MODEL, 90.0), (HERO_MODEL, 120.0)):
        try:
            out = await _gemini_direct_image(
                prompt=full_edit_prompt,
                image_b64_list=[img_data],
                timeout=timeout,
                model=model,
                aspect_ratio=_nearest_aspect_label(src_aspect),
            )
            if out:
                logger.info(f"Edit completed via {model}")
                break
        except asyncio.TimeoutError as e:
            last_err = e
            break  # never stack a second billed call on top of a slow one
        except Exception as e:  # noqa: BLE001
            last_err = e
            logger.warning(f"Edit via {model} failed: {e}")
    if not out:
        if isinstance(last_err, asyncio.TimeoutError):
            raise HTTPException(status_code=504, detail="Edit took too long. Please try again.")
        raise friendly_llm_error(last_err or Exception("edit failed"), is_owner=(current.get("role") == "owner"))

    out = enforce_aspect(out, src_aspect)
    scene_id = payload.scene_id or "edit"
    scene_name = next((s["name"] for s in SCENES if s["id"] == scene_id), "Edit")
    render_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    try:
        await db.renders.insert_one({
            "_id": render_id,
            "scene_id": scene_id,
            "scene_name": scene_name,
            "styles": [],
            "image": out,
            "thumbnail": make_thumbnail(out),
            "status": "done",
            "created_at": now,
            "completed_at": now,
            "created_by_id": current["id"],
            "created_by_name": current["name"],
            "created_by_email": current["email"],
            "parent_render_id": payload.parent_id,
            "edit_instruction": instruction[:500],
            "is_edit": True,
            "pinned": False,
        })
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to persist edit render: {e}")
    return {"success": True, "id": render_id, "image": f"data:image/jpeg;base64,{out}"}


# ---------------------------------------------------------------------------

# Auth + User Management
# ---------------------------------------------------------------------------
@api_router.post("/auth/login")
async def auth_login(payload: LoginRequest, request: Request):
    email = payload.email.strip().lower()
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    jti = str(uuid.uuid4())
    ua = request.headers.get("user-agent", "")
    ip = (
        request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "")
    )
    device = parse_device_label(ua)
    now = datetime.now(timezone.utc)
    await db.sessions.insert_one({
        "_id": jti,
        "user_id": user["_id"],
        "user_email": user["email"],
        "user_name": user.get("name") or user["email"],
        "ua": ua[:500],
        "ip": ip[:64],
        "device_label": device["label"],
        "device_kind": device["kind"],
        "device_os": device["os"],
        "device_browser": device["browser"],
        "created_at": now,
        "last_seen_at": now,
        "expires_at": now + timedelta(days=JWT_TOKEN_DAYS),
    })

    token = create_user_token(user["_id"], user["email"], user.get("role", "staff"), jti)
    return {
        "token": token,
        "expires_in_days": JWT_TOKEN_DAYS,
        "user": {
            "id": user["_id"],
            "email": user["email"],
            "name": user.get("name") or user["email"],
            "role": user.get("role", "staff"),
        },
    }


@api_router.post("/auth/logout")
async def auth_logout(current: dict = Depends(get_current_user)):
    if current.get("jti"):
        await db.sessions.delete_one({"_id": current["jti"]})
    return {"ok": True}


@api_router.get("/auth/me")
async def auth_me(current: dict = Depends(get_current_user)):
    return current


# ---------------------------------------------------------------------------
# Sessions (active devices)
# ---------------------------------------------------------------------------
def _session_to_dict(s: dict, current_jti: str = None) -> dict:
    return {
        "id": s["_id"],
        "user_id": s.get("user_id"),
        "user_name": s.get("user_name"),
        "user_email": s.get("user_email"),
        "nickname": s.get("nickname") or "",
        "device_label": s.get("device_label") or "Unknown device",
        "device_kind": s.get("device_kind") or "Desktop",
        "device_os": s.get("device_os"),
        "device_browser": s.get("device_browser"),
        "ip": s.get("ip"),
        "created_at": s["created_at"].isoformat() if s.get("created_at") else None,
        "last_seen_at": s["last_seen_at"].isoformat() if s.get("last_seen_at") else None,
        "expires_at": s["expires_at"].isoformat() if s.get("expires_at") else None,
        "is_current": s["_id"] == current_jti,
    }


@api_router.get("/sessions")
async def list_sessions(current: dict = Depends(get_current_user)):
    """Owner sees ALL active sessions; staff only sees their own."""
    q = {} if current["role"] == "owner" else {"user_id": current["id"]}
    cursor = db.sessions.find(q).sort("last_seen_at", -1)
    items = []
    async for s in cursor:
        items.append(_session_to_dict(s, current.get("jti")))
    return {"items": items, "count": len(items)}


@api_router.delete("/sessions/{session_id}")
async def revoke_session(session_id: str, current: dict = Depends(get_current_user)):
    s = await db.sessions.find_one({"_id": session_id})
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    if current["role"] != "owner" and s.get("user_id") != current["id"]:
        raise HTTPException(status_code=403, detail="Not allowed")
    await db.sessions.delete_one({"_id": session_id})
    return {"revoked": True, "was_current": session_id == current.get("jti")}


@api_router.patch("/sessions/{session_id}")
async def rename_session(session_id: str, payload: UpdateSessionRequest, current: dict = Depends(get_current_user)):
    s = await db.sessions.find_one({"_id": session_id})
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    if current["role"] != "owner" and s.get("user_id") != current["id"]:
        raise HTTPException(status_code=403, detail="Not allowed")
    if payload.nickname is None:
        return {"ok": True}
    nickname = payload.nickname.strip()[:60]
    await db.sessions.update_one({"_id": session_id}, {"$set": {"nickname": nickname}})
    return {"ok": True, "nickname": nickname}


@api_router.post("/sessions/revoke-user/{user_id}")
async def revoke_all_user_sessions(user_id: str, _: dict = Depends(require_owner)):
    """Owner: log this user out of every device at once."""
    res = await db.sessions.delete_many({"user_id": user_id})
    return {"revoked": res.deleted_count}


@api_router.get("/users")
async def list_users(_: dict = Depends(require_owner)):
    cursor = db.users.find({}).sort("created_at", 1)
    items = []
    async for u in cursor:
        items.append({
            "id": u["_id"],
            "email": u["email"],
            "name": u.get("name") or u["email"],
            "role": u.get("role", "staff"),
            "render_cap_override": u.get("render_cap_override") if isinstance(u.get("render_cap_override"), int) else None,
            "created_at": u["created_at"].isoformat() if u.get("created_at") else None,
        })
    return {"items": items, "count": len(items)}


@api_router.post("/users")
async def create_user(payload: CreateUserRequest, _: dict = Depends(require_owner)):
    email = payload.email.strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Valid email required")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Name required")
    role = (payload.role or "staff").lower()
    if role not in {"staff", "owner"}:
        raise HTTPException(status_code=400, detail="Role must be staff or owner")
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=409, detail="Email already exists")
    user_id = str(uuid.uuid4())
    await db.users.insert_one({
        "_id": user_id,
        "email": email,
        "name": payload.name.strip(),
        "password_hash": hash_password(payload.password),
        "role": role,
        "created_at": datetime.now(timezone.utc),
    })
    return {"id": user_id, "email": email, "name": payload.name.strip(), "role": role}


@api_router.patch("/users/{user_id}")
async def update_user(user_id: str, payload: UpdateUserRequest, _: dict = Depends(require_owner)):
    user = await db.users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    update = {}

    if payload.name is not None and payload.name.strip():
        update["name"] = payload.name.strip()

    if payload.email is not None and payload.email.strip():
        new_email = payload.email.strip().lower()
        if "@" not in new_email:
            raise HTTPException(status_code=400, detail="Valid email required")
        if new_email != user["email"]:
            clash = await db.users.find_one({"email": new_email, "_id": {"$ne": user_id}})
            if clash:
                raise HTTPException(status_code=409, detail="Email already in use")
            update["email"] = new_email

    if payload.password is not None and payload.password:
        if len(payload.password) < 6:
            raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
        update["password_hash"] = hash_password(payload.password)

    if payload.role is not None:
        new_role = payload.role.lower()
        if new_role not in {"staff", "owner"}:
            raise HTTPException(status_code=400, detail="Role must be staff or owner")
        if new_role != user.get("role"):
            if user.get("role") == "owner" and new_role == "staff":
                owner_count = await db.users.count_documents({"role": "owner"})
                if owner_count <= 1:
                    raise HTTPException(status_code=400, detail="Cannot demote the last owner")
            update["role"] = new_role

    unset: dict = {}
    if payload.render_cap_override is not None:
        rco = payload.render_cap_override
        if rco == -1:
            unset["render_cap_override"] = ""
        elif rco >= 0:
            update["render_cap_override"] = rco
        else:
            raise HTTPException(
                status_code=400,
                detail="render_cap_override must be >=0 (set), -1 (clear), or omitted",
            )

    if update or unset:
        mongo_op: dict = {}
        if update:
            mongo_op["$set"] = update
        if unset:
            mongo_op["$unset"] = unset
        await db.users.update_one({"_id": user_id}, mongo_op)
        # Refresh creator labels on persisted renders + stats
        ren_set = {}
        stat_set = {}
        if "name" in update:
            ren_set["created_by_name"] = update["name"]
            stat_set["user_name"] = update["name"]
        if "email" in update:
            ren_set["created_by_email"] = update["email"]
            stat_set["user_email"] = update["email"]
        if ren_set:
            await db.renders.update_many({"created_by_id": user_id}, {"$set": ren_set})
        if stat_set:
            await db.usage_stats.update_many({"user_id": user_id}, {"$set": stat_set})
    return {"ok": True, "updated": list(update.keys()) + [f"-{k}" for k in unset.keys()]}


@api_router.delete("/users/{user_id}")
async def delete_user(user_id: str, owner: dict = Depends(require_owner)):
    user = await db.users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user["_id"] == owner["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    if user.get("role") == "owner":
        owner_count = await db.users.count_documents({"role": "owner"})
        if owner_count <= 1:
            raise HTTPException(status_code=400, detail="Cannot delete the last owner")
    await db.users.delete_one({"_id": user_id})
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Quota + runtime-adjustable render caps
# ---------------------------------------------------------------------------
@api_router.get("/me/quota")
async def my_quota(current: dict = Depends(get_current_user)):
    """Return the calling user's own effective 24h caps + usage. Never
    exposes anyone else's data — only reads from `current`."""
    eff_per_user, eff_global = await _resolve_caps(current)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    my_count = await db.render_events.count_documents(
        {"user_id": current["id"], "created_at": {"$gte": cutoff}}
    )
    global_count = await db.render_events.count_documents(
        {"created_at": {"$gte": cutoff}}
    )
    is_owner = current.get("role") == "owner"
    override = current.get("render_cap_override") if isinstance(current.get("render_cap_override"), int) else None
    return {
        "per_user_24h": eff_per_user,
        "global_24h": eff_global,
        "my_24h_count": my_count,
        "global_24h_count": global_count,
        "override": override,
        "exempt_from_per_user_cap": is_owner,
    }


@api_router.get("/settings/render-caps")
async def get_render_caps(_: dict = Depends(require_owner)):
    """Owner-only. Returns the live settings doc plus the env fallback
    values so the UI can show 'seeded from env' vs 'live override'."""
    doc = await db.settings.find_one({"_id": "render_caps"})
    return {
        "per_user_24h": doc.get("per_user_24h") if doc else None,
        "global_24h": doc.get("global_24h") if doc else None,
        "updated_at": doc.get("updated_at").isoformat() if doc and doc.get("updated_at") else None,
        "updated_by": doc.get("updated_by") if doc else None,
        "env_default_per_user_24h": RENDER_CAP_PER_USER_24H,
        "env_default_global_24h": RENDER_CAP_GLOBAL_24H,
    }


@api_router.patch("/settings/render-caps")
async def patch_render_caps(payload: RenderCapsUpdate, owner: dict = Depends(require_owner)):
    """Owner-only. Update live 24h caps. 0 or negative means unlimited.
    Only fields explicitly passed are updated."""
    update: dict = {}
    if payload.per_user_24h is not None:
        update["per_user_24h"] = int(payload.per_user_24h)
    if payload.global_24h is not None:
        update["global_24h"] = int(payload.global_24h)
    if not update:
        raise HTTPException(status_code=400, detail="Nothing to update")
    update["updated_at"] = datetime.now(timezone.utc)
    update["updated_by"] = owner.get("email") or owner.get("id")
    await db.settings.update_one(
        {"_id": "render_caps"},
        {"$set": update},
        upsert=True,
    )
    doc = await db.settings.find_one({"_id": "render_caps"})
    return {
        "ok": True,
        "per_user_24h": doc.get("per_user_24h") if doc else None,
        "global_24h": doc.get("global_24h") if doc else None,
        "updated_at": doc.get("updated_at").isoformat() if doc and doc.get("updated_at") else None,
        "updated_by": doc.get("updated_by") if doc else None,
    }


# ---------------------------------------------------------------------------
# Renders gallery (any authenticated user)
# ---------------------------------------------------------------------------
@api_router.get("/renders")
async def list_renders(
    current: dict = Depends(get_current_user),
    limit: int = 24,
    skip: int = 0,
    since: Optional[str] = None,
    mine: int = 0,
    pinned: int = 0,
    q: Optional[str] = None,
):
    limit = max(1, min(100, int(limit)))
    skip = max(0, int(skip))
    # Only show completed renders in the gallery (skip pending/failed jobs).
    # Legacy rows without a status field are treated as 'done'.
    q_dict = {"status": {"$nin": ["pending", "failed"]}}
    # ACCESS CONTROL — a staff user must see only their own renders. This
    # is enforced HERE, server-side, regardless of query parameters. The
    # `mine` flag remains meaningful only for owners (who can toggle
    # between all-renders and just-theirs from the UI).
    is_owner = current.get("role") == "owner"
    if not is_owner:
        q_dict["created_by_id"] = current["id"]
    elif mine:
        q_dict["created_by_id"] = current["id"]
    if pinned:
        q_dict["pinned"] = True
    if since:
        try:
            since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
            if since_dt.tzinfo is None:
                since_dt = since_dt.replace(tzinfo=timezone.utc)
            q_dict["created_at"] = {"$gte": since_dt}
        except Exception:
            pass
    # Free-text search — matches either the user-entered title or the
    # scene name. Escaped with re.escape so user input can never be
    # interpreted as a regex; capped at 80 chars. Added on top of the
    # existing filter, never replacing it — the access-control clause
    # above (created_by_id for non-owners) still applies.
    if q is not None:
        q_stripped = q.strip()[:80]
        if q_stripped:
            pattern = re.escape(q_stripped)
            q_dict["$or"] = [
                {"title": {"$regex": pattern, "$options": "i"}},
                {"scene_name": {"$regex": pattern, "$options": "i"}},
            ]
    total = await db.renders.count_documents(q_dict)
    cursor = (
        db.renders.find(q_dict, {"image": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
    )
    items = []
    async for doc in cursor:
        item = {
            "id": doc["_id"],
            "scene_id": doc.get("scene_id"),
            "scene_name": doc.get("scene_name"),
            "title": doc.get("title"),
            "styles": doc.get("styles", []),
            "thumbnail": f"data:image/jpeg;base64,{doc.get('thumbnail', '')}",
            "created_at": doc["created_at"].isoformat(),
            "created_by_id": doc.get("created_by_id"),
            "created_by_name": doc.get("created_by_name"),
            "pinned": bool(doc.get("pinned")),
            "feedback": doc.get("feedback"),
        }
        # Owner sees who created each render (needed to attribute in the
        # gallery); staff do not, so we don't leak colleague emails.
        if is_owner:
            item["created_by_email"] = doc.get("created_by_email")
        items.append(item)
    return {"items": items, "count": len(items), "total": total, "skip": skip, "limit": limit}


@api_router.get("/renders/{render_id}")
async def get_render(render_id: str, current: dict = Depends(get_current_user)):
    doc = await db.renders.find_one({"_id": render_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Render not found")
    if current["role"] != "owner" and doc.get("created_by_id") != current["id"]:
        raise HTTPException(status_code=403, detail="Not allowed")
    out = {
        "id": doc["_id"],
        "scene_id": doc.get("scene_id"),
        "scene_name": doc.get("scene_name"),
        "title": doc.get("title"),
        "styles": doc.get("styles", []),
        "image": f"data:image/jpeg;base64,{doc.get('image', '')}",
        "created_at": doc["created_at"].isoformat(),
        "created_by_name": doc.get("created_by_name"),
        "pinned": bool(doc.get("pinned")),
        "feedback": doc.get("feedback"),
    }
    if current["role"] == "owner":
        out["created_by_email"] = doc.get("created_by_email")
    return out


@api_router.post("/renders/{render_id}/pin")
async def pin_render(
    render_id: str,
    payload: PinRequest,
    current: dict = Depends(get_current_user),
):
    """Pin a render → survives the 30-day TTL forever. Unpin restores TTL.
    Partial-filter TTL index on `pinned: {$ne: true}` does the magic —
    no data mutation required beyond the `pinned` flag on the doc."""
    doc = await db.renders.find_one({"_id": render_id}, {"_id": 1, "created_by_id": 1})
    if not doc:
        raise HTTPException(status_code=404, detail="Render not found")
    # Staff can pin their own; owner can pin anyone's
    if current["role"] != "owner" and doc.get("created_by_id") != current["id"]:
        raise HTTPException(status_code=403, detail="You can only pin your own renders")
    now = datetime.now(timezone.utc)
    if payload.pinned:
        update = {
            "$set": {
                "pinned": True,
                "pinned_at": now,
                "pinned_by_id": current["id"],
                "pinned_by_name": current["name"],
            }
        }
    else:
        update = {
            "$set": {"pinned": False},
            "$unset": {"pinned_at": "", "pinned_by_id": "", "pinned_by_name": ""},
        }
    await db.renders.update_one({"_id": render_id}, update)
    return {"ok": True, "pinned": bool(payload.pinned)}


@api_router.patch("/renders/{render_id}/title")
async def rename_render(
    render_id: str,
    payload: TitleRequest,
    current: dict = Depends(get_current_user),
):
    """Rename a render. Same ownership rule as pin_render: owner can
    rename anyone's, staff only their own. Empty title clears the name."""
    doc = await db.renders.find_one({"_id": render_id}, {"_id": 1, "created_by_id": 1})
    if not doc:
        raise HTTPException(status_code=404, detail="Render not found")
    # Staff can rename their own; owner can rename anyone's
    if current["role"] != "owner" and doc.get("created_by_id") != current["id"]:
        raise HTTPException(status_code=403, detail="You can only rename your own renders")
    raw = payload.title
    stored: Optional[str]
    if raw is None:
        stored = None
    else:
        trimmed = raw.strip()[:80]
        stored = trimmed if trimmed else None
    await db.renders.update_one({"_id": render_id}, {"$set": {"title": stored}})
    return {"ok": True, "title": stored}


@api_router.delete("/renders/{render_id}")
async def delete_render(render_id: str, current: dict = Depends(get_current_user)):
    # Owner can delete any; staff can only delete their own
    doc = await db.renders.find_one({"_id": render_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Render not found")
    if current["role"] != "owner" and doc.get("created_by_id") != current["id"]:
        raise HTTPException(status_code=403, detail="Not allowed")
    await db.renders.delete_one({"_id": render_id})
    return {"deleted": True}


@api_router.post("/renders/{render_id}/feedback")
async def render_feedback(
    render_id: str,
    payload: FeedbackRequest,
    current: dict = Depends(get_current_user),
):
    """Record thumbs-up/down on a render. Stored on the render doc + an
    append-only feedback_log collection for future analytics. Note: real LLM
    fine-tuning is not performed — this builds a curated dataset for later use
    (top-rated examples in prompts, best-of gallery tag, scene/style insights)."""
    rating = (payload.rating or "").strip().lower()
    if rating not in ("up", "down"):
        raise HTTPException(status_code=400, detail="rating must be 'up' or 'down'")
    doc = await db.renders.find_one({"_id": render_id}, {"_id": 1})
    if not doc:
        raise HTTPException(status_code=404, detail="Render not found")
    now = datetime.now(timezone.utc)
    note = (payload.note or "").strip()[:500] or None
    await db.renders.update_one(
        {"_id": render_id},
        {
            "$set": {
                "feedback": rating,
                "feedback_by_id": current["id"],
                "feedback_by_name": current["name"],
                "feedback_at": now,
                **({"feedback_note": note} if note else {}),
            }
        },
    )
    await db.feedback_log.insert_one({
        "_id": str(uuid.uuid4()),
        "render_id": render_id,
        "rating": rating,
        "note": note,
        "user_id": current["id"],
        "user_name": current["name"],
        "user_email": current["email"],
        "created_at": now,
    })
    return {"ok": True, "rating": rating}


@api_router.get("/analytics/feedback")
async def analytics_feedback(_: dict = Depends(require_owner)):
    """Aggregate feedback overview — owner only."""
    cursor = db.renders.find(
        {"feedback": {"$in": ["up", "down"]}},
        {"feedback": 1, "scene_id": 1, "scene_name": 1, "styles": 1, "created_by_name": 1, "feedback_at": 1},
    )
    up = 0
    down = 0
    by_scene = {}
    async for d in cursor:
        f = d.get("feedback")
        sid = d.get("scene_id") or "unknown"
        bs = by_scene.setdefault(sid, {"scene_id": sid, "scene_name": d.get("scene_name") or sid, "up": 0, "down": 0})
        if f == "up":
            up += 1
            bs["up"] += 1
        elif f == "down":
            down += 1
            bs["down"] += 1
    total = up + down
    return {
        "total": total,
        "up": up,
        "down": down,
        "satisfaction_pct": round((up / total) * 100, 1) if total else None,
        "by_scene": list(by_scene.values()),
    }


# ---------------------------------------------------------------------------
# Analytics — per-staff usage counts (owner only)
# ---------------------------------------------------------------------------
@api_router.get("/analytics/usage")
async def analytics_usage(_: dict = Depends(require_owner)):
    """Returns per-user totals for: this month, this year, all-time."""
    now = datetime.now(timezone.utc)
    cy, cm = now.year, now.month

    # All stats once — small docs, fast
    cursor = db.usage_stats.find({})
    by_user = {}
    grand_total = {"month": 0, "year": 0, "all": 0}
    async for s in cursor:
        uid = s.get("user_id") or "unknown"
        if uid not in by_user:
            by_user[uid] = {
                "user_id": uid,
                "user_name": s.get("user_name") or "—",
                "user_email": s.get("user_email") or "",
                "month": 0,
                "year": 0,
                "all": 0,
                "last_at": s.get("last_at"),
            }
        cnt = int(s.get("count", 0))
        by_user[uid]["all"] += cnt
        grand_total["all"] += cnt
        if s.get("year") == cy:
            by_user[uid]["year"] += cnt
            grand_total["year"] += cnt
            if s.get("month") == cm:
                by_user[uid]["month"] += cnt
                grand_total["month"] += cnt
        # keep latest last_at
        la = s.get("last_at")
        if la and (not by_user[uid].get("last_at") or la > by_user[uid]["last_at"]):
            by_user[uid]["last_at"] = la

    items = []
    for u in by_user.values():
        items.append({
            **u,
            "last_at": u["last_at"].isoformat() if u.get("last_at") else None,
        })
    items.sort(key=lambda x: -x["all"])

    return {
        "current_year": cy,
        "current_month": cm,
        "totals": grand_total,
        "users": items,
    }


@api_router.get("/analytics/monthly")
async def analytics_monthly(_: dict = Depends(require_owner), months: int = 12):
    """Last N months breakdown — for the bar chart."""
    months = max(1, min(24, int(months)))
    now = datetime.now(timezone.utc)
    # build the list of (year, month) keys we care about
    keys = []
    y, m = now.year, now.month
    for _ in range(months):
        keys.append((y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    keys.reverse()

    # fetch stats overlapping that window
    earliest_y, earliest_m = keys[0]
    cursor = db.usage_stats.find({
        "$or": [
            {"year": {"$gt": earliest_y}},
            {"year": earliest_y, "month": {"$gte": earliest_m}},
        ]
    })

    bucket = {(y, m): {"total": 0, "by_user": {}} for (y, m) in keys}
    async for s in cursor:
        k = (s.get("year"), s.get("month"))
        if k not in bucket:
            continue
        cnt = int(s.get("count", 0))
        bucket[k]["total"] += cnt
        uid = s.get("user_id") or "unknown"
        bu = bucket[k]["by_user"].setdefault(uid, {
            "user_id": uid,
            "user_name": s.get("user_name") or "—",
            "count": 0,
        })
        bu["count"] += cnt

    series = []
    for (y, m) in keys:
        b = bucket[(y, m)]
        series.append({
            "year": y,
            "month": m,
            "label": f"{['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][m-1]} {str(y)[-2:]}",
            "total": b["total"],
            "by_user": list(b["by_user"].values()),
        })
    return {"months": months, "series": series}


@api_router.get("/analytics/spend")
async def analytics_spend(current: dict = Depends(require_owner)):
    """Cost overview in INR — owner only.

    Spend is now computed from REAL model-call rows in `model_calls`
    (populated after the Feb 2026 meter). `renders` counts are still
    read from `usage_stats` unchanged. Historic renders before the
    meter existed contribute to `renders` but NOT to `spend_inr`;
    the frontend surfaces `tracking_since` so this is transparent."""
    try:
        fx = float(os.environ.get("USD_TO_INR", "84.0"))
    except ValueError:
        fx = 84.0
    prices_usd = _get_model_prices()

    now = datetime.now(timezone.utc)
    cy, cm = now.year, now.month
    eff_per_user, eff_global = await _resolve_caps(current)

    # ── Render counts from usage_stats (unchanged) ─────────────────────
    total_renders = 0
    month_renders = 0
    year_renders = 0
    async for s in db.usage_stats.find({}):
        cnt = int(s.get("count", 0))
        total_renders += cnt
        if s.get("year") == cy:
            year_renders += cnt
            if s.get("month") == cm:
                month_renders += cnt

    # ── Real model-call aggregation from model_calls ──────────────────
    def _price_usd(model: str) -> float:
        return float(prices_usd.get(model, DEFAULT_MODEL_PRICE_USD))

    total_spend_usd = 0.0
    year_spend_usd = 0.0
    month_spend_usd = 0.0
    total_calls = 0
    year_calls = 0
    month_calls = 0
    per_model_month: dict = {}
    outcome_month = {"ok": 0, "empty": 0, "timeout": 0, "error": 0}

    async for c in db.model_calls.find({}):
        model = c.get("model") or ""
        outcome = c.get("outcome") or "ok"
        ca = c.get("created_at")
        price = _price_usd(model)
        total_spend_usd += price
        total_calls += 1
        if ca and ca.year == cy:
            year_spend_usd += price
            year_calls += 1
            if ca.month == cm:
                month_spend_usd += price
                month_calls += 1
                slot = per_model_month.setdefault(model, {"calls": 0, "spend_usd": 0.0})
                slot["calls"] += 1
                slot["spend_usd"] += price
                if outcome in outcome_month:
                    outcome_month[outcome] += 1

    # Earliest tracked call — surfaces the "tracking since" honesty line
    earliest = await db.model_calls.find({}, {"created_at": 1}).sort("created_at", 1).limit(1).to_list(length=1)
    tracking_since = earliest[0]["created_at"].date().isoformat() if earliest else None

    # Derived averages — avg_cost_per_render is now REAL spend / renders,
    # not a flat constant. Same value drives cost_per_render_inr for
    # frontend compatibility.
    avg_inr = (
        round((total_spend_usd * fx) / total_renders, 2)
        if total_renders > 0
        else 0.0
    )

    by_model = sorted(
        [
            {
                "model": m,
                "calls": v["calls"],
                "spend_inr": round(v["spend_usd"] * fx, 2),
            }
            for m, v in per_model_month.items()
        ],
        key=lambda x: x["spend_inr"],
        reverse=True,
    )

    return {
        # Keys the frontend already reads — unchanged shape
        "currency": "INR",
        "fx_rate_inr_per_usd": round(fx, 4),
        "cost_per_render_usd": (
            round(total_spend_usd / total_renders, 4) if total_renders > 0 else 0.0
        ),
        "cost_per_render_inr": avg_inr,
        "all_time": {
            "renders": total_renders,
            "spend_inr": round(total_spend_usd * fx, 2),
        },
        "this_year": {
            "renders": year_renders,
            "spend_inr": round(year_spend_usd * fx, 2),
        },
        "this_month": {
            "renders": month_renders,
            "spend_inr": round(month_spend_usd * fx, 2),
        },
        "avg_cost_per_render_inr": avg_inr,
        # New keys — real meter
        "calls": {
            "all_time": total_calls,
            "this_year": year_calls,
            "this_month": month_calls,
        },
        "by_model": by_model,
        "by_outcome": outcome_month,
        "tracking_since": tracking_since,
        "caps": {
            "per_user_24h": eff_per_user,
            "global_24h": eff_global,
            "my_24h_count": await db.render_events.count_documents(
                {"user_id": current["id"], "created_at": {"$gte": now - timedelta(hours=24)}}
            ),
            "global_24h_count": await db.render_events.count_documents(
                {"created_at": {"$gte": now - timedelta(hours=24)}}
            ),
        },
    }


# ---------------------------------------------------------------------------
# Startup — seed owner + indexes
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# One-time setup per server instance — indexes + owner seed.
# Vercel does not reliably run FastAPI startup events, so this runs lazily on
# the first request each instance receives (guarded by a lock).
# ---------------------------------------------------------------------------
_ready = False
_ready_lock = asyncio.Lock()


async def ensure_ready() -> None:
    global _ready
    if _ready:
        return
    async with _ready_lock:
        if _ready:
            return
        try:
            await _setup_db()
        except Exception as e:  # noqa: BLE001
            logger.error(f"Setup error: {e}", exc_info=True)
        _ready = True


async def _setup_db() -> None:
    # TTL index — pinned renders are excluded (they live forever).
    desired_ttl = RENDER_TTL_SECONDS
    desired_filter = {"pinned": False}
    existing_ttl = existing_filter = existing_name = None
    try:
        info = await db.renders.index_information()
        for name, spec in info.items():
            keys = spec.get("key") or []
            if any(k[0] == "created_at" for k in keys) and "expireAfterSeconds" in spec:
                existing_ttl = spec["expireAfterSeconds"]
                existing_filter = spec.get("partialFilterExpression")
                existing_name = name
                break
    except Exception:
        pass
    if existing_ttl != desired_ttl or existing_filter != desired_filter:
        if existing_name:
            try:
                await db.renders.drop_index(existing_name)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"Could not drop old TTL index {existing_name}: {e}")
        await db.renders.create_index("created_at", expireAfterSeconds=desired_ttl, partialFilterExpression=desired_filter)

    await db.users.create_index("email", unique=True)
    await db.settings.update_one(
        {"_id": "render_caps"},
        {"$setOnInsert": {
            "per_user_24h": RENDER_CAP_PER_USER_24H,
            "global_24h": RENDER_CAP_GLOBAL_24H,
            "updated_at": datetime.now(timezone.utc),
            "updated_by": None,
        }},
        upsert=True,
    )
    await db.renders.create_index(
        "idempotency_key", unique=True,
        partialFilterExpression={"idempotency_key": {"$type": "string"}},
    )
    await db.renders.create_index([("created_by_id", 1), ("created_at", -1)])
    await db.model_calls.create_index("created_at", expireAfterSeconds=60 * 60 * 24 * 400)
    await db.render_events.create_index([("user_id", 1), ("created_at", -1)])
    await db.render_events.create_index("created_at", expireAfterSeconds=60 * 60 * 48)
    await db.usage_stats.create_index([("year", -1), ("month", -1)])
    await db.usage_stats.create_index("user_id")
    await db.sessions.create_index("user_id")
    await db.sessions.create_index("expires_at", expireAfterSeconds=0)
    await db.prompt_history.create_index([("kind", 1), ("key", 1), ("saved_at", -1)])

    owner_email = (os.environ.get("OWNER_EMAIL") or "").strip().lower()
    owner_password = os.environ.get("OWNER_PASSWORD")
    owner_name = (os.environ.get("OWNER_NAME") or "Owner").strip()
    if not owner_email or not owner_password:
        logger.error("OWNER_EMAIL / OWNER_PASSWORD not set in env")
        return
    if await db.users.find_one({"role": "owner"}) is None:
        try:
            await db.users.insert_one({
                "_id": str(uuid.uuid4()),
                "email": owner_email,
                "name": owner_name,
                "password_hash": hash_password(owner_password),
                "role": "owner",
                "created_at": datetime.now(timezone.utc),
            })
            logger.info(f"Owner bootstrapped from env: {owner_email}")
        except DuplicateKeyError:
            pass


@app.middleware("http")
async def _ensure_ready_mw(request: Request, call_next):
    if request.url.path.startswith("/api"):
        await ensure_ready()
    return await call_next(request)


app.include_router(api_router)


# Kubernetes liveness/readiness probe — hit at root (no /api prefix) by the
# orchestrator. Must return 200 quickly without DB dependency.
@app.get("/health")
async def root_health():
    return {"status": "ok"}


# CORS — we use Bearer tokens (no cookies), so credentials must be False
# when allow_origins is "*". Browsers reject the combo otherwise.
_cors_env = os.environ.get('CORS_ORIGINS', '*').strip()
if _cors_env == '*' or not _cors_env:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in _cors_env.split(',') if o.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
