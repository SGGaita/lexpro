import { useApp } from "../context/AppContext";

/** Renders children only if the signed-in user's role has `perm` (or any of `anyOf`). */
export default function Can({ perm, anyOf, children, fallback = null }) {
  const { can } = useApp();
  const allowed = perm ? can(perm) : (anyOf || []).some((p) => can(p));
  return allowed ? children : fallback;
}
