"use client";
import { useApp } from "@/components/Shell";

/** Frame for the non-chat pages: a top bar with the sidebar button, then a scrolling column. */
export default function Page({ children }: { children: React.ReactNode }) {
  const { menuButton } = useApp();
  return (
    <>
      <div className="topbar">{menuButton}</div>
      <div className="scroller"><div className="page">{children}</div></div>
    </>
  );
}
