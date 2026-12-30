import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {
  title: "AMKA | Business finances",
  description:
    "Record business income and expenses, review transactions and understand recorded financial activity.",
  robots: { index: false, follow: false },
};
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en-ZA">
      <body>{children}</body>
    </html>
  );
}
