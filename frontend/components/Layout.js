import { useEffect, useState } from "react";
import { useRouter } from "next/router";
import { Box, Drawer, IconButton, Typography, useMediaQuery } from "@mui/material";
import MenuIcon from "@mui/icons-material/Menu";
import Sidebar from "./Sidebar";
import { useApp } from "../context/AppContext";

export default function Layout({ children, title, requireAny }) {
  const router = useRouter();
  const { isAuthenticated, loading, mfaSetupRequired, can } = useApp();
  const allowed = !requireAny || requireAny.some((p) => can(p));
  const narrow = useMediaQuery("(max-width:900px)");
  const [menuOpen, setMenuOpen] = useState(false);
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
      {narrow ? (
        <Drawer open={menuOpen} onClose={() => setMenuOpen(false)}
          PaperProps={{ sx: { width: "var(--sidebar-width)", background: "var(--bg-surface)" } }}>
          <Sidebar inDrawer onNavigate={() => setMenuOpen(false)} />
        </Drawer>
      ) : <Sidebar />}
      <Box sx={{ flex: 1, minWidth: 0, ml: narrow ? 0 : "var(--sidebar-width)", display: "flex", flexDirection: "column", minHeight: "100vh" }}>
        <Box sx={{ px: { xs: 1.5, sm: 3 }, py: 1.75, borderBottom: "1px solid var(--border)", background: "rgba(10,15,26,0.85)", backdropFilter: "blur(8px)", position: "sticky", top: 0, zIndex: 50, display: "flex", alignItems: "center", gap: 1 }}>
          {narrow && (
            <IconButton size="small" aria-label="Open menu" onClick={() => setMenuOpen(true)} sx={{ color: "var(--text-primary)" }}>
              <MenuIcon fontSize="small" />
            </IconButton>
          )}
          <Typography sx={{ fontSize: "0.95rem", fontWeight: 600, color: "var(--text-primary)", letterSpacing: "-0.01em", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {title}
          </Typography>
        </Box>
        <Box sx={{ flex: 1, p: { xs: 1.5, sm: 3 }, background: "var(--bg-base)", minWidth: 0 }}>
          {allowed ? children : (
            <Box sx={{ maxWidth: 480, mx: "auto", mt: 8, textAlign: "center" }}>
              <Typography sx={{ fontWeight: 600, mb: 1 }}>This page isn't available for your role</Typography>
              <Typography sx={{ fontSize: "0.85rem", color: "var(--text-muted)" }}>
                Ask your firm's Admin if you need access.
              </Typography>
            </Box>
          )}
        </Box>
      </Box>
    </Box>
  );
}
