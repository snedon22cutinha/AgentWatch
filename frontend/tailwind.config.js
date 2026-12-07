/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Neutrals for text, borders and surfaces.
        ink: {
          50: "#f6f6f4",
          100: "#ededea",
          200: "#dededa",
          300: "#c6c6c1",
          400: "#8a8b85",
          500: "#686963",
          600: "#51524d",
          700: "#3b3c38",
          800: "#272825",
          900: "#171815",
        },
        // Actions, links, focus and the current page. Same hue as the first chart series.
        accent: {
          50: "#eef4fc",
          500: "#2a6fc4",
          600: "#1b5aa8",
          700: "#154884",
        },
      },
      borderRadius: { DEFAULT: "3px", md: "4px", lg: "6px" },
      fontFamily: {
        sans: ['"IBM Plex Sans"', "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};
