import Link from "next/link";
import Page from "@/components/Page";

export default function NotFound() {
  return <Page><div className="panel empty"><strong>That page does not exist</strong><Link href="/">Start a new chat</Link></div></Page>;
}
