/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#eef4ff", 100: "#d9e6ff", 200: "#bcd3ff", 300: "#8eb4fc",
          400: "#5c8bf8", 500: "#3b6ef5", 600: "#2f5ae0", 700: "#2647b4",
          800: "#233f8f", 900: "#1e3670", 950: "#152245",
        },
        // Neutral greys instead of Tailwind's blue-tinted slate, so dark mode is
        // black rather than navy. Only the dark end differs much in practice.
        slate: {
          50: "#f8f8f8", 100: "#f1f1f1", 200: "#e4e4e4", 300: "#d0d0d0",
          400: "#a3a3a3", 500: "#737373", 600: "#525252", 700: "#2e2e2e",
          800: "#171717", 900: "#0a0a0a", 950: "#000000",
        },
      },
    },
  },
  plugins: [],
};
