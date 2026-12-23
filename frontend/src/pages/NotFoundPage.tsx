import { Link } from "react-router-dom";
import { Empty } from "../components/ui";

export default function NotFoundPage() {
  return <Empty title="This page does not exist" action={<Link className="font-medium text-accent hover:underline" to="/">Start new research</Link>} />;
}
