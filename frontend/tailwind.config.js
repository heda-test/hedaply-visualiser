/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: ["class"],
  content: ["./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    container: {
      center: true,
      padding: "2rem",
      screens: { "2xl": "1400px" },
    },
    extend: {
      fontFamily: {
        display: ['Inter', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        sans: ['Inter', 'ui-sans-serif', 'system-ui', 'sans-serif'],
      },
      colors: {
        heda: {
          // Venio palette — beige base, olive primary, blue accent, ink text
          cream: '#F1EADD',
          paper: '#FBF7F0',
          ink: '#22221B',
          mute: '#7A7466',
          line: '#E2D8C5',
          gold: '#65783C',
          'gold-soft': '#7A8E4C',
          'gold-tint': '#E7EAD6',
          olive: '#65783C',
          'olive-dark': '#4E5D2D',
          'olive-tint': '#E7EAD6',
          blue: '#3956D8',
          'blue-tint': '#E3E8FA',
        },
        border: "hsl(var(--border))",
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        primary: {
          DEFAULT: "hsl(var(--primary))",
          foreground: "hsl(var(--primary-foreground))",
        },
        secondary: {
          DEFAULT: "hsl(var(--secondary))",
          foreground: "hsl(var(--secondary-foreground))",
        },
        destructive: {
          DEFAULT: "hsl(var(--destructive))",
          foreground: "hsl(var(--destructive-foreground))",
        },
        muted: {
          DEFAULT: "hsl(var(--muted))",
          foreground: "hsl(var(--muted-foreground))",
        },
        accent: {
          DEFAULT: "hsl(var(--accent))",
          foreground: "hsl(var(--accent-foreground))",
        },
        card: {
          DEFAULT: "hsl(var(--card))",
          foreground: "hsl(var(--card-foreground))",
        },
      },
      keyframes: {
        shimmer: {
          '0%': { backgroundPosition: '-200% 0' },
          '100%': { backgroundPosition: '200% 0' },
        },
        'fade-up': {
          '0%': { opacity: 0, transform: 'translateY(8px)' },
          '100%': { opacity: 1, transform: 'translateY(0)' },
        },
        loaderPop: {
          '0%':   { opacity: 0, transform: 'scale(0.6) rotate(-12deg)' },
          '55%':  { opacity: 1, transform: 'scale(1.08) rotate(2deg)' },
          '100%': { opacity: 1, transform: 'scale(1) rotate(0deg)' },
        },
        loaderFade: {
          '0%':   { opacity: 0, transform: 'translateY(4px)' },
          '100%': { opacity: 1, transform: 'translateY(0)' },
        },
      },
      animation: {
        shimmer: 'shimmer 2.2s linear infinite',
        'fade-up': 'fade-up .45s ease-out both',
        loaderPop: 'loaderPop .45s cubic-bezier(.34,1.56,.64,1) both',
        loaderFade: 'loaderFade .35s ease-out both',
      },
    },
  },
  plugins: [require("tailwindcss-animate")],
};
