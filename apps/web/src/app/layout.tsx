import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";
import { Shell } from "@/components/shell/Shell";
import { AnimatedBackgroundGlass } from "@/components/glass/specialized/animated-background-glass";

// Set the glass theme before first paint so there is no light/dark flash (FollowColorScheme keeps it in sync after).
const themeScript = `document.documentElement.dataset.theme = matchMedia("(prefers-color-scheme: dark)").matches ? "glass" : "light";`;

const geist = Geist({ variable: "--font-geist", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Sparks",
  description: "Automatic checking of ship noon reports, performance and emissions, with a local language model.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" data-theme="light" suppressHydrationWarning className={`${geist.variable} ${geistMono.variable} antialiased`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="min-h-[100dvh]">
        <Providers>
          {/* showCenterOrb is fixed so the server and client render the same markup */}
          <AnimatedBackgroundGlass showCenterOrb={false} className="-z-10" />
          <Shell>{children}</Shell>
        </Providers>
      </body>
    </html>
  );
}
