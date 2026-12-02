import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

export type Theme = "light" | "dark";
export type TextSize = "sm" | "md" | "lg";
const KEY = "saw_theme";
const SIZE_KEY = "saw_text_size";
// Everything is sized in rem, so the root font size scales the whole UI.
const ROOT_PX: Record<TextSize, string> = { sm: "15px", md: "16px", lg: "17.5px" };
export const TEXT_SIZES: { value: TextSize; label: string }[] = [
  { value: "sm", label: "Small" },
  { value: "md", label: "Default" },
  { value: "lg", label: "Large" },
];

function initialTheme(): Theme {
  const saved = localStorage.getItem(KEY) as Theme | null;
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function initialSize(): TextSize {
  const saved = localStorage.getItem(SIZE_KEY) as TextSize | null;
  return saved && saved in ROOT_PX ? saved : "md";
}

function apply(theme: Theme): void {
  document.documentElement.classList.toggle("dark", theme === "dark");
  localStorage.setItem(KEY, theme);
}

function applySize(size: TextSize): void {
  document.documentElement.style.fontSize = ROOT_PX[size];
  localStorage.setItem(SIZE_KEY, size);
}

const Ctx = createContext<{
  theme: Theme;
  toggle: () => void;
  textSize: TextSize;
  setTextSize: (s: TextSize) => void;
} | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(() => {
    const t = initialTheme();
    apply(t);
    return t;
  });
  const [textSize, setSize] = useState<TextSize>(() => {
    const s = initialSize();
    applySize(s);
    return s;
  });
  const toggle = useCallback(() => {
    setTheme((prev) => {
      const next: Theme = prev === "dark" ? "light" : "dark";
      apply(next);
      return next;
    });
  }, []);
  const setTextSize = useCallback((s: TextSize) => {
    applySize(s);
    setSize(s);
  }, []);
  return <Ctx.Provider value={{ theme, toggle, textSize, setTextSize }}>{children}</Ctx.Provider>;
}

export function useTheme() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useTheme must be used within ThemeProvider");
  return ctx;
}
