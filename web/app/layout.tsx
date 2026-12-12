import type { Metadata, Viewport } from "next";
import "./globals.css";
import RegistarSW from "./registar-sw";

export const metadata: Metadata = {
  title: "Lista de compras",
  description: "Lista de compras partilhada com comparação de preços",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icon.svg", apple: "/apple-touch-icon.png" },
  appleWebApp: { capable: true, title: "Compras", statusBarStyle: "default" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#1f6f4a",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="pt">
      <body>{children}<RegistarSW /></body>
    </html>
  );
}
