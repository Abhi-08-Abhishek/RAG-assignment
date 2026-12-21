import "./globals.css";

export const metadata = {
  title: "Polaris",
  description: "Find passages in a PDF and see the original page numbers.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
