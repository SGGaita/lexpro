import { useEffect } from "react";
import { useRouter } from "next/router";
import { Box, Typography } from "@mui/material";
import Sidebar from "./Sidebar";
import { useApp } from "../context/AppContext";

export default function Layout({ children, title }) {
  const router = useRouter();
  const { isAuthenticated, loading, mfaSetupRequired } = useApp();
  const onSecurityPage = router.pathname === "/settings/security";

  useEffect(() => {
    if (loading) return;
    if (!isAuthenticated) router.replace("/login");
    // Roles that need two-step verification can't use the app until it's set up.
    else if (mfaSetupRequired && !onSecurityPage) router.replace("/settings/security");
  }, [isAuthenticated, loading, mfaSetupRequired, onSecurityPage]);

  if (loading || !isAuthenticated || (mfaSetupRequired && !onSecurityPage)) return null;

  return (
    <Box sx={{ display: "flex", minHeight: "100vh" }}>
      <Sidebar />
      <Box sx={{ flex: 1, ml: "var(--sidebar-width)", display: "flex", flexDirection: "column", minHeight: "100vh" }}>
        <Box sx={{ px: 3, py: 1.75, borderBottom: "1px solid var(--border)", background: "rgba(10,15,26,0.85)", backdropFilter: "blur(8px)", position: "sticky", top: 0, zIndex: 50 }}>
          <Typography sx={{ fontSize: "0.95rem", fontWeight: 600, color: "var(--text-primary)", letterSpacing: "-0.01em" }}>
            {title}
          </Typography>
        </Box>
        <Box sx={{ flex: 1, p: 3, background: "var(--bg-base)" }}>{children}</Box>
      </Box>
    </Box>
  );
}
