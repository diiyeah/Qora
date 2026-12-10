import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "QORA | Quantum Computing & Adaptive Learning Platform",
  description:
    "Execution-grounded quantum computing development IDE, multi-backend simulator engine, verified AI repair, and adaptive learning.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="antialiased">
        {children}
      </body>
    </html>
  );
}
