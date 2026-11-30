import React from "react";
import {
  BookOpen,
  Castle,
  Compass,
  Computer,
  Crown,
  Flame,
  Globe,
  Moon,
  Sparkles,
  Wand2,
} from "lucide-react";
import type { ThemeHeroIcon } from "../../types";

export const THEME_HERO_ICON_OPTIONS: ReadonlyArray<{
  id: ThemeHeroIcon;
  label: string;
}> = [
  { id: "computer", label: "Terminal" },
  { id: "book_open", label: "Grimoire" },
  { id: "flame", label: "Hearth" },
  { id: "sparkles", label: "Studio" },
  { id: "compass", label: "Compass" },
  { id: "moon", label: "Twilight" },
  { id: "crown", label: "Crown" },
  { id: "castle", label: "Citadel" },
  { id: "wand", label: "Arcana" },
  { id: "globe", label: "World" },
];

export interface ThemeHeroIconGlyphProps {
  icon: ThemeHeroIcon;
  size?: number;
  color?: string;
}

export const ThemeHeroIconGlyph: React.FC<ThemeHeroIconGlyphProps> = ({
  icon,
  size = 32,
  color = "var(--accent-amber)",
}) => {
  switch (icon) {
    case "book_open":
      return <BookOpen size={size} color={color} />;
    case "flame":
      return <Flame size={size} color={color} />;
    case "sparkles":
      return <Sparkles size={size} color={color} />;
    case "compass":
      return <Compass size={size} color={color} />;
    case "moon":
      return <Moon size={size} color={color} />;
    case "crown":
      return <Crown size={size} color={color} />;
    case "castle":
      return <Castle size={size} color={color} />;
    case "wand":
      return <Wand2 size={size} color={color} />;
    case "globe":
      return <Globe size={size} color={color} />;
    case "computer":
    default:
      return <Computer size={size} color={color} />;
  }
};
