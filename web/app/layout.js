import "./globals.css";

export const metadata = {
  title: "Interior layout agent",
  description: "Describe an office room and get a checked 2D layout.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
