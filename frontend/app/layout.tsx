import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = { title: "CounselBot · Legal Research Workbench", description: "Private local legal research" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
