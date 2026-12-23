import type { Metadata } from "next";
import localFont from "next/font/local";
import type { ReactNode } from "react";
import "./globals.css";

const plexSans = localFont({
  src: [{ path: "./fonts/IBMPlexSans-Variable.woff2", weight: "400 600", style: "normal" }],
  variable: "--font-plex-sans",
  display: "swap",
});

const plexSerif = localFont({
  src: [
    { path: "./fonts/IBMPlexSerif-400.woff2", weight: "400", style: "normal" },
    { path: "./fonts/IBMPlexSerif-500.woff2", weight: "500", style: "normal" },
    { path: "./fonts/IBMPlexSerif-600.woff2", weight: "600", style: "normal" },
  ],
  variable: "--font-plex-serif",
  display: "swap",
});

const plexMono = localFont({
  src: [
    { path: "./fonts/IBMPlexMono-400.woff2", weight: "400", style: "normal" },
    { path: "./fonts/IBMPlexMono-500.woff2", weight: "500", style: "normal" },
  ],
  variable: "--font-plex-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "MedNav – Local EHR Navigator",
  description: "Local, offline clinical EHR navigation agent with sourced answers.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${plexSans.variable} ${plexSerif.variable} ${plexMono.variable}`}>
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
