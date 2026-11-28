"""Default scene prompts and prop sets for the Hedaply AI Visualiser.

These are only DEFAULTS — the owner can edit every one of them in
Admin → Prompts, and saved edits (in MongoDB) win over this file.

Written from the Nov 2026 design-language notes (see the "Design inspos"
folder): warm, curated, curvy, craft-led interiors — walnut / burl / oak,
arches and pill shapes, framed and grooved panels, designed handles.

How a scene prompt is used
--------------------------
SCENE text        = the fixed part: camera, the unit, where the customer's
                    material goes, design details, what must stay clear.
PROP SET (1 of 3) = rotates every render: the props + the light / time of day,
                    so two renders of the same scene never look identical.
DESIGN STYLE      = chosen by staff (or the default look): colours, patterns,
                    shapes of everything AROUND the material.
"""

DEFAULT_SCENE_PROMPTS = {
    "wardrobe": (
        "Photorealistic editorial photograph of a full-height bedroom wardrobe in an upscale Indian home. "
        "3/4 view from about 3 m, 35 mm lens, eye level; the whole wardrobe in frame with a slice of the room around it.\n"
        "THE UNIT: a built-in wardrobe ≈2.7 m tall and 3–3.6 m wide against a FLAT, straight wall, 4–6 tall shutters plus a loft row. "
        "Give the shutters real joinery design, never flat slabs. Choose ONE design language and repeat it on every shutter: "
        "(a) framed shutters with an arched or pill-shaped inset panel; "
        "(b) shutters divided by 2–3 crisp V-grooves into a tall-and-short rhythm; "
        "(c) a slim reeded strip down one edge of each shutter that doubles as the handle; "
        "(d) plain tall shutters crowned by a stepped, fluted cornice band. "
        "Handles are a design feature: long slim bars, half-moon pulls, turned bobbin pulls or scalloped edge pulls.\n"
        "ONE bay breaks the rhythm: a backlit open niche with 3 shelves, OR a shutter of fluted glass in a slim dark frame showing a softly lit interior.\n"
        "CUSTOMER MATERIAL: MAIN = the shutter faces (or the shutter frames, if an inset design is used). "
        "ACCENT = the insets, the loft row, the niche lining or the cornice band.\n"
        "AROUND IT: plaster or limewash walls, oak or herringbone floor, a soft hidden light line above the loft.\n"
        "KEEP CLEAR: nothing hangs on or leans against the shutters."
    ),
    "kitchen": (
        "Photorealistic editorial photograph of a modular kitchen in an upscale Indian apartment. "
        "Wide 3/4 view, 28–35 mm lens, eye level; the island in the foreground, the back wall behind.\n"
        "THE UNIT: an L-shaped or parallel kitchen with a central island (≈2.4 m) whose end is softly rounded. "
        "Base units and tall units with designed fronts; upper cabinets with ARCHED fluted-glass shutters in slim frames; "
        "a backsplash of vertical fluted tiles or one continuous stone slab; a slim floating shelf with a light line beneath. "
        "Give the island front a design: vertical reeding, a scalloped lower edge with a hidden light line, or framed panels; "
        "a breakfast counter may rest on one turned bobbin-shaped leg. Handles: long slim bars or integrated finger grooves.\n"
        "CUSTOMER MATERIAL: MAIN = base shutters, tall units and island sides. "
        "ACCENT = the upper-cabinet frames, an island band, the open-shelf backs or a pair of tall units.\n"
        "AROUND IT: quartz or marble counters (never the customer's material), warm oak or large stone floor, "
        "pendant lights over the island, warm under-cabinet light.\n"
        "KEEP CLEAR: nothing stuck on the shutters; counters lightly styled only."
    ),
    "bed-back": (
        "Photorealistic editorial photograph of a master bedroom, focused on the wall behind the bed. "
        "Straight-on or slight 3/4 view, 35 mm lens, eye level, symmetrical; the full king bed fills the lower ~40% of the frame "
        "and the feature wall fills the upper ~60%.\n"
        "THE FEATURE WALL: floor-to-ceiling panelling behind the bed, wider than the bed. Give it architecture — choose ONE: "
        "(a) large panels with a curved or arched top edge and a slim trim; "
        "(b) tall full-height panels joined by slim shadow gaps, with a warm light reveal in each joint; "
        "(c) a tall central panel with a rounded top, flanked by narrower side panels; "
        "(d) panels divided by crisp V-grooves into a calm grid. "
        "A warm hidden light line washes the panels from above or from behind the headboard.\n"
        "THE BED: a low upholstered bed with a sculpted headboard (wavy, scalloped or rounded); keep the headboard LOW (top ≤ 1.1 m from the floor) so most of the material wall stays visible, in a fabric tone that complements the wall; "
        "layered bedding; two bedside tables with lamps or hanging pendants.\n"
        "CUSTOMER MATERIAL: MAIN = the feature-wall panels. ACCENT = side wing panels, a horizontal band, the panel trim or the bedside tables.\n"
        "KEEP CLEAR: absolutely nothing hangs on the material wall — no art, mirror, frame or shelf."
    ),
    "tv-unit": (
        "Photorealistic editorial photograph of a living-room TV wall. "
        "Straight-on or gentle 3/4 view, 28–35 mm lens, eye level; the whole wall in frame, with the edge of a sofa and coffee table in the foreground for scale.\n"
        "THE UNIT: a full-width, floor-to-ceiling media wall. A 75-inch slim TV sits on a calm central panel; "
        "a long floating console (≈2.4–3 m) below, its drawer fronts designed — reeded fronts or slim framed drawers. "
        "Flanking the TV: tall jaali / slatted screen panels OR backlit open niches with 3 shelves. "
        "Optionally a contrasting frame band runs around the TV panel.\n"
        "CUSTOMER MATERIAL: MAIN = the large wall panels around the TV. ACCENT = the console, the frame band or the niche lining.\n"
        "AROUND IT: plaster walls, oak or herringbone floor, a cove light at the ceiling edge, a warm glow in the niches.\n"
        "KEEP CLEAR: the TV is the only thing on the material panels — no art or shelves fixed onto them."
    ),
    "home-theater": (
        "Photorealistic editorial photograph of a private home theatre in an Indian villa. "
        "3/4 view from the back corner, 24–28 mm lens, slightly above seat height; the screen visible but dark.\n"
        "THE ROOM: a dark, intimate screening room. Side walls clad full-height in the customer's material as acoustic panels — "
        "tall panels separated by deep V-grooves, or slim vertical slats with shadow gaps. "
        "A stepped platform with two rows of recliners (4 front, 3 back); a large screen on the front wall in black acoustic fabric "
        "(never the customer's material); a starry or cove-lit ceiling; small step lights on the risers.\n"
        "CUSTOMER MATERIAL: MAIN = the side-wall panels. ACCENT = the back wall, the platform fascia or a ceiling band.\n"
        "LIGHT: night only — cove glow, wall-washers grazing the panels, step lights. No daylight.\n"
        "KEEP CLEAR: nothing on the material panels except slim wall-washer sconces."
    ),
    "living-room": (
        "Photorealistic editorial photograph of an upscale Indian living room. "
        "Wide 3/4 view, 28 mm lens, eye level; the feature wall in the background, the seating in the middle ground.\n"
        "THE FEATURE WALL: one full-height wall in the customer's material, treated as architecture — choose ONE: "
        "(a) tall panels around an arched, backlit niche or arched opening edged with a slim bobbin / bead trim; "
        "(b) a floor-to-ceiling shelving wall with backlit shelves in a framed grid; "
        "(c) panels split by V-grooves with a slim brass inlay line.\n"
        "THE ROOM: a deep low sofa (curved or modular), two accent chairs, a sculptural coffee table, a large rug, "
        "a statement pendant or chandelier, a tall window with drapery on one side.\n"
        "CUSTOMER MATERIAL: MAIN = the feature wall. ACCENT = the shelving frames, a sideboard or the niche lining.\n"
        "KEEP CLEAR: art and mirrors go on other walls, never on the material wall (a backlit niche may hold one object)."
    ),
    "bedroom": (
        "Photorealistic editorial photograph of a complete master bedroom in an upscale Indian home. "
        "Wide 3/4 view, 24–28 mm lens, eye level, showing the bed wall and the wardrobe wall together.\n"
        "IN ONE FRAME: a king bed against a panelled feature wall, a full-height wardrobe on the side wall, and a slim dressing console.\n"
        "DESIGN: the bed wall and the wardrobe share ONE design language — framed or pill-inset panels, or panels divided by crisp V-grooves. "
        "The wardrobe has designed handles (long bars, half-moon or bobbin pulls) and one backlit niche or fluted-glass bay.\n"
        "THE BED: a low upholstered bed with a sculpted headboard (wavy, scalloped or rounded), kept low (≤ 1.1 m) in a fabric tone that complements the materials; layered bedding; bedside tables with lamps.\n"
        "CUSTOMER MATERIAL: MAIN = wardrobe shutters + bed-wall panels. ACCENT = the wardrobe loft or insets, the bedside tables or the dressing console.\n"
        "KEEP CLEAR: nothing on the material surfaces — no art on the bed wall, no mirror on the shutters."
    ),
    "ceiling": (
        "Photorealistic editorial photograph looking UP at a designed false ceiling in an upscale living or dining room. "
        "Low camera, 20–24 mm lens, tilted up about 35°; the ceiling fills at least 60% of the frame, with a glimpse of the room below in soft focus.\n"
        "THE CEILING: choose ONE language: "
        "(a) a timber coffer grid — deep beams in the customer's material with insets of woven cane or plaster; "
        "(b) a central drop panel in the customer's material with softly curved ends and a stepped plaster surround; "
        "(c) a plaster ceiling with 3–4 curved stepped grooves following a flowing line around a central raft lined in the customer's material; "
        "(d) a classic moulded cornice with panel frames, the customer's material filling the central field. "
        "Warm hidden cove light along the steps; one statement pendant or chandelier from the centre.\n"
        "CUSTOMER MATERIAL: MAIN = the beams / central raft / drop panel. ACCENT = a perimeter band or the beam undersides.\n"
        "BELOW (small, soft focus): only the top of a sofa or dining table and one plant — never a full styled room."
    ),
    "doors": (
        "Photorealistic editorial photograph of a statement door — a main entrance door or a large internal pivot door in an upscale Indian home. "
        "3/4 view, 35 mm lens, eye level; the full door height in frame with the wall and floor around it.\n"
        "THE DOOR: tall (2.4–3.0 m), one wide leaf or a double leaf, faced in the customer's material, with ONE design language: "
        "(a) flowing routed groove lines in an organic pattern, with a sculpted carved pull; "
        "(b) a grid of panels separated by deep V-grooves or slim raised mouldings; "
        "(c) vertical boards of alternating widths separated by deep shadow gaps; "
        "(d) a curved cut-out zone filled with an ACCENT material, edged with a slim brass trim.\n"
        "HARDWARE: a long vertical pull (1.2–1.8 m) in brass, bronze or matte black with a discreet smart lock — or a sculpted wooden pull for the organic design. "
        "A bedroom-door version may use a slim lever handle instead.\n"
        "AROUND IT: textured stone, lime plaster or fluted wall cladding (never the customer's material), "
        "a stone threshold with thin brass inlay lines, a recessed downlight or two grazing light lines.\n"
        "CUSTOMER MATERIAL: MAIN = the door face. ACCENT = the inlay zone, the frame / architrave or a side panel.\n"
        "KEEP CLEAR: nothing fixed on the door except its handle and lock."
    ),
}


# 3 prop sets per scene — they ROTATE (render 1 → set A, render 2 → set B …),
# so "3 Variations" always gives three visibly different takes. Each set
# carries the props AND the light / time of day.
DEFAULT_PROP_SETS = {
    "wardrobe": [
        {"name": "Morning calm", "text": "Soft morning daylight from a side window through sheer linen. A velvet dressing stool, a slim mirror leaning on the SIDE wall, a folded throw on a low bench, a low bowl with one dried stem."},
        {"name": "Evening boutique", "text": "Evening: warm lamp pools and a glowing niche, no daylight. A jewel-tone velvet pouf, a vintage patterned rug, a tall ceramic floor lamp, folded knits and perfume bottles in the niche."},
        {"name": "Collected", "text": "Golden-hour light raking across the floor. A cane or rattan armchair, a patterned runner rug, a tall plant in a stone pot, a pleated fabric pendant."},
    ],
    "kitchen": [
        {"name": "Breakfast", "text": "Bright morning daylight. A bowl of lemons, a sourdough loaf on a wooden board, a vase of eucalyptus on the island, two cane bar stools."},
        {"name": "Café", "text": "Soft afternoon light. An espresso machine, ceramic canisters on the floating shelf, potted herbs, two upholstered stools, a woven runner rug."},
        {"name": "Dinner party", "text": "Evening: pendants glowing over the island, under-cabinet light on. Wine glasses and a carafe, a low flower arrangement, candles, sculptural stools, a patterned runner."},
    ],
    "bed-back": [
        {"name": "Calm", "text": "Soft dawn light through sheer curtains. Plain linen bedding with a folded textured throw, ceramic bedside lamps, a stack of books, a bud vase."},
        {"name": "Collected", "text": "Golden-hour light. A pair of patterned upholstered ottomans at the foot of the bed, a pleated paper pendant on each side, patterned cushions, a Persian-style rug."},
        {"name": "Botanical", "text": "Evening lamplight. An olive tree in a stone pot beside the bed, a velvet bench at the foot, sculptural glass pendants, a tapestry or mural panel on the SIDE wall only."},
    ],
    "tv-unit": [
        {"name": "Gallery", "text": "Afternoon daylight. Console styled with a ceramic vase of dried grasses and stacked art books, one small sculpture per niche, a bouclé sofa edge in the foreground."},
        {"name": "Evening", "text": "Evening: a warm table lamp on the console, glowing niches. A velvet sofa with patterned cushions, a burl or stone coffee table with flowers."},
        {"name": "Green", "text": "Soft morning light. A tall plant beside the wall, a woven rattan pendant, a jute rug, a linen sofa."},
    ],
    "home-theater": [
        {"name": "Club", "text": "Cognac leather recliners, a walnut side console with a brass lamp and a whisky decanter, deep patterned carpet."},
        {"name": "Velvet", "text": "Velvet recliners in a deep colour, cashmere throws, small side tables with reading lamps, a starry ceiling."},
        {"name": "Modern", "text": "Charcoal leather recliners, linear step lights, a small snack-bar nook in the back corner with brass accents."},
    ],
    "living-room": [
        {"name": "Afternoon gallery", "text": "Golden afternoon light through the window. A gallery of 4–6 frames on a SIDE wall, a curved bouclé sofa, velvet accent chairs, a fiddle-leaf fig."},
        {"name": "Evening lounge", "text": "Warm evening lamps, no daylight. A deep leather or velvet sofa, a patterned rug, a statement glass pendant, a tall sculptural floor lamp, a monstera."},
        {"name": "Collected", "text": "Soft morning light. Patterned accent chairs, stacked books and quirky ceramics on the coffee table, a large Persian rug, an olive tree."},
    ],
    "bedroom": [
        {"name": "Morning", "text": "Soft morning light through sheer linen. Linen bedding, books and a bud vase on the bedside, a velvet stool and a round mirror at the dressing console (on a non-material wall)."},
        {"name": "Golden hour", "text": "Golden-hour light. A pair of patterned ottomans at the foot of the bed, pleated paper pendants, a Persian-style rug, patterned cushions."},
        {"name": "Evening", "text": "Evening lamplight. An olive tree in a stone pot, a velvet bench, sculptural glass pendants, a perfume tray on the console."},
    ],
    "ceiling": [
        {"name": "Daylight", "text": "Bright midday light from a tall window. A sculptural cluster pendant; below, a sofa top and a vase of stems."},
        {"name": "Dining", "text": "Evening, cove light glowing. A long linear pendant over a dining table set with candles below."},
        {"name": "Dusk", "text": "Dusk: cove light glowing against fading daylight. A pleated fabric chandelier; below, the top of a tall plant."},
    ],
    "doors": [
        {"name": "Welcome", "text": "Evening, warm and welcoming. A slim console beside the door with a vase of stems and a key tray, a round mirror on the SIDE wall, a runner rug."},
        {"name": "Daylight", "text": "Soft daylight from a side window. A tall plant in a stone pot, a wall sconce, a bench with a cushion."},
        {"name": "Gallery", "text": "Warm downlights. A sculptural object on a plinth, a patterned runner, two small framed artworks on the SIDE wall."},
    ],
}


DEFAULT_LOOK = (
    "DEFAULT LOOK (no design style chosen): warm, curated and editorial — warm white / cream plaster backdrop, "
    "natural oak or stone floor, brushed brass, soft curves, layered warm light; one small accent colour in cushions or flowers."
)


PALETTE_RULES = """PALETTE — THE CUSTOMER'S MATERIALS ARE THE HERO:
- Build the room's colours FROM the customer's samples. Walls, ceiling, mouldings and other large surfaces are calm neutrals that flatter them: warm white, cream, greige, soft stone, or a pale tint of a sample's own tone.
- BIG FURNITURE COMPLEMENTS TOO: the bed and headboard, sofa, large chairs, curtains and big rugs use tones that sit close to the customer's materials (lighter, darker or warmer versions of them, or soft neutrals) — never a large saturated block that pulls the eye away.
- Strong colour and bold pattern from the design style go only into small and medium things: cushions, throws, a vase, flowers, art, poufs, bedside tables, lamps.
- Never introduce a new strong colour (green, blue, red, rust, etc.) on any wall, ceiling, panelling or large piece of furniture.
- Maximalist exception: pattern may also cover ONE wall that is not the customer's material — kept tonal and muted, in colours drawn from the samples.
- Test: the first thing the eye lands on must be the customer's material."""


MATERIAL_RULES = """FIDELITY:
The attached sample images ARE the customer's real products.
- Render each material EXACTLY as in its sample: same grain, figure, colour, gloss and finish.
- Never change the sample into a different texture: no fluting, carving, 3D relief or embossing ACROSS the whole surface unless the sample itself has it.
- DESIGN GROOVES ARE ALLOWED when they make the design better: a few crisp STRAIGHT V-grooves dividing a panel, shadow gaps between panels, reeded edge strips. Grooves are cuts INTO the material — their depth shows the same material — and the flat areas between them stay exactly like the sample. Use ONE groove language per surface, never busy.
- A FLAT sample must stay FLAT: never route outlines, pill / oval / square shapes, raised or sunken panels, or anything that looks embossed, carved or quilted into it. A real frame around a separate inset panel is joinery and is fine; a shape pressed or routed into one board is not. (Only the door scene may use flowing groove lines.)
- Fluting, reeding and carving are also welcome on everything that is NOT the customer's material (cornices, frames, plinths, glass, tiles).
- 3D / TEXTURED SAMPLES (carved tiles, relief, fluting, weave): the sample's own relief IS the design. Clad simple, flat, full-size panels with it and repeat its modules at the sample's real size, keeping their exact shape, depth and grain direction — never reshape them into pillows, domes or bigger blocks, and never add another panel design (arches, pill panels, grooves) on top. This overrides any panel-design option in the scene.
- Think like a joiner using the real board: design the unit around the material, never repaint it."""
