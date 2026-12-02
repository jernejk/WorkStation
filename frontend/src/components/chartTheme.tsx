import { useTheme } from "../theme/ThemeContext";

// Hex values mirror tailwind.config.js (brand + neutral slate) and Tailwind's amber/emerald/rose 500s.
export const CLASS_COLOUR = {
  customer: "#f59e0b",
  partner: "#0ea5e9",
  internal: "#3b6ef5",
  microsoft: "#10b981",
  unknown: "#a3a3a3",
} as const;

export function useChartTheme() {
  const { theme } = useTheme();
  const dark = theme === "dark";
  return {
    dark,
    axis: dark ? "#a3a3a3" : "#525252",
    grid: dark ? "#2e2e2e" : "#e4e4e4",
    bar: dark ? "#5c8bf8" : "#3b6ef5",
    barAlt: dark ? "#8eb4fc" : "#2647b4",
    cursor: dark ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.04)",
    surface: dark ? "#171717" : "#ffffff",
    text: dark ? "#f1f1f1" : "#0a0a0a",
    classes: CLASS_COLOUR,
  };
}
