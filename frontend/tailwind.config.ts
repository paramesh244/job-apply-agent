import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}", "./lib/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: "var(--paper)",
        surface: "var(--surface)",
        ink: "var(--ink)",
        muted: "var(--muted)",
        line: "var(--line)",
        navy: { DEFAULT: "var(--navy)", soft: "var(--navy-soft)" },
        amber: { DEFAULT: "var(--amber)", soft: "var(--amber-soft)" },
        ok: { DEFAULT: "var(--ok)", soft: "var(--ok-soft)" },
        bad: { DEFAULT: "var(--bad)", soft: "var(--bad-soft)" },
      },
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
      },
      fontSize: {
        // Modular scale (~1.2) on a 15px base for a dense operator UI.
        xs: ["12px", "16px"],
        sm: ["13px", "18px"],
        base: ["15px", "22px"],
        lg: ["18px", "26px"],
        xl: ["22px", "28px"],
        "2xl": ["27px", "32px"],
      },
      borderRadius: { sm: "4px", DEFAULT: "6px", lg: "10px" },
    },
  },
  plugins: [],
};

export default config;
