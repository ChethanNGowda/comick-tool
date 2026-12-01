import type { Metadata } from "next";
import { AppHeader } from "../components/app-header";
import "./globals.css";
export const metadata: Metadata = { title: "CatalogDesk", description: "Private media catalog management" };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body><AppHeader/>{children}</body></html>;
}
