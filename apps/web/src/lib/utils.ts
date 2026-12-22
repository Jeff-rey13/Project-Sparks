// From shadcn-glass-ui v2.11.2 (Apache-2.0). See src/components/glass/README.md.
// ========================================
// GLASS THEME UTILITIES
// ========================================

import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/**
 * Combine class names with Tailwind merge support (shadcn standard)
 * @param inputs - Array of class values
 * @returns Merged class string
 */
export const cn = (...inputs: ClassValue[]): string => {
  return twMerge(clsx(inputs));
};
