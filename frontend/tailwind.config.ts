import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-plex-sans)", "system-ui", "-apple-system", "sans-serif"],
        serif: ["var(--font-plex-serif)", "Georgia", "serif"],
        mono: ["var(--font-plex-mono)", "SFMono-Regular", "Menlo", "monospace"],
      },
      colors: {
        ink: {
          50: "#F4F7F7",
          100: "#E3EBEB",
          200: "#C2D2D3",
          300: "#82999D",
          400: "#52737A",
          500: "#47696F",
          600: "#37535A",
          700: "#2E434A",
          800: "#243540",
          900: "#15242B",
          950: "#0C171C",
        },
        signal: {
          50: "#EFF8F6",
          100: "#D7EEEA",
          200: "#AEDCD5",
          300: "#7BC3B9",
          400: "#4CA49A",
          500: "#2F8A81",
          600: "#237069",
          700: "#1E5A55",
          800: "#194743",
          900: "#123733",
        },
        vital: {
          50: "#F3F9F0",
          100: "#E2F0DA",
          500: "#4F8A3D",
          600: "#3F7231",
          700: "#335C28",
        },
        caution: {
          50: "#FBF4E8",
          100: "#F4E5C6",
          500: "#C08A2D",
          600: "#A3721F",
          700: "#855C18",
        },
        critical: {
          50: "#FBF0EF",
          100: "#F4DBD8",
          500: "#BF4B3F",
          600: "#A73A2F",
          700: "#8B2F26",
        },
      },
      boxShadow: {
        plate: "0 1px 0 rgba(21, 36, 43, 0.04), 0 8px 24px -12px rgba(21, 36, 43, 0.16)",
        lift: "0 2px 4px rgba(21, 36, 43, 0.06), 0 16px 40px -16px rgba(21, 36, 43, 0.24)",
        glass: "inset 0 1px 0 rgba(255,255,255,0.6), 0 1px 2px rgba(21,36,43,0.05)",
      },
      backgroundImage: {
        blueprint:
          "linear-gradient(rgba(46,67,74,0.055) 1px, transparent 1px), linear-gradient(90deg, rgba(46,67,74,0.055) 1px, transparent 1px)",
        "blueprint-fine":
          "linear-gradient(rgba(46,67,74,0.035) 1px, transparent 1px), linear-gradient(90deg, rgba(46,67,74,0.035) 1px, transparent 1px)",
      },
      keyframes: {
        "pulse-ring": {
          "0%": { transform: "scale(0.9)", opacity: "0.7" },
          "70%": { transform: "scale(1.6)", opacity: "0" },
          "100%": { transform: "scale(1.6)", opacity: "0" },
        },
        "ecg-trace": {
          from: { strokeDashoffset: "200" },
          to: { strokeDashoffset: "0" },
        },
        "drift-slow": {
          "0%, 100%": { transform: "translateY(0px)" },
          "50%": { transform: "translateY(-6px)" },
        },
      },
      animation: {
        "pulse-ring": "pulse-ring 2s cubic-bezier(0.4, 0, 0.6, 1) infinite",
        "ecg-trace": "ecg-trace 2.4s linear infinite",
        "drift-slow": "drift-slow 7s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};

export default config;
