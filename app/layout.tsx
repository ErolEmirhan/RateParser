import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Rate Parser Workbench",
  description: "Freight offer parsing workbench"
};

export default function RootLayout({
  children
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="tr">
      <body>{children}</body>
    </html>
  );
}
