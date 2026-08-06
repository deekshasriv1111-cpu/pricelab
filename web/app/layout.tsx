import type { Metadata } from "next";
import { Archivo, Archivo_Black, IBM_Plex_Mono } from "next/font/google";
import "./globals.css";

const body = Archivo({ subsets: ["latin"], variable: "--font-body" });
const display = Archivo_Black({ subsets: ["latin"], weight: "400", variable: "--font-display" });
const mono = IBM_Plex_Mono({ subsets: ["latin"], weight: ["400", "700"], variable: "--font-mono" });

export const metadata: Metadata = {
  title: "PriceLab — what does this AI feature cost, and what should you charge?",
  description:
    "Interactive unit-economics simulator for LLM features: cost per request, gross margin, break-even volume, and a sensitivity ranking showing which input actually moves the number. Modelled on published provider prices, not measured.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className={`${body.variable} ${display.variable} ${mono.variable}`}>{children}</body>
    </html>
  );
}
