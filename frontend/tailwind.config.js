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
          cream: '#F5F2EA',
          paper: '#FFFFFF',
          ink: '#1C1A14',
          mute: '#8B8578',
          line: '#E8E1D0',
          gold: '#B8860B',
          'gold-soft': '#D4A628',
          'gold-tint': '#FBF2D8',
          olive: '#8C9A5F',
          'olive-dark': '#6F7C47',
          'olive-tint': '#E8EBD7',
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
