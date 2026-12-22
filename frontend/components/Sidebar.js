import { useMemo, useState } from "react";
import { useRouter } from "next/router";
import Link from "next/link";
import { Avatar, Box, Divider, IconButton, Menu, MenuItem, Tooltip, Typography } from "@mui/material";
import DashboardOutlinedIcon from "@mui/icons-material/DashboardOutlined";
import PeopleOutlinedIcon from "@mui/icons-material/PeopleOutlined";
import GavelOutlinedIcon from "@mui/icons-material/GavelOutlined";
import DescriptionOutlinedIcon from "@mui/icons-material/DescriptionOutlined";
import CalendarMonthOutlinedIcon from "@mui/icons-material/CalendarMonthOutlined";
import ReceiptLongOutlinedIcon from "@mui/icons-material/ReceiptLongOutlined";
import TimerOutlinedIcon from "@mui/icons-material/TimerOutlined";
import BadgeOutlinedIcon from "@mui/icons-material/BadgeOutlined";
import FactCheckOutlinedIcon from "@mui/icons-material/FactCheckOutlined";
import SettingsOutlinedIcon from "@mui/icons-material/SettingsOutlined";
import ShieldOutlinedIcon from "@mui/icons-material/ShieldOutlined";
import LogoutOutlinedIcon from "@mui/icons-material/LogoutOutlined";
import MoreVertIcon from "@mui/icons-material/MoreVert";
import KeyboardArrowDownIcon from "@mui/icons-material/KeyboardArrowDown";
import { useApp } from "../context/AppContext";

// Navigation, grouped by what the work is about. `perms`: shown if the role has any of them.
const SECTIONS = [
  {
    id: "home",
    items: [{ label: "Dashboard", href: "/dashboard", icon: DashboardOutlinedIcon }],
  },
  {
    id: "practice",
    title: "Practice",
    items: [
      { label: "Clients", href: "/clients", icon: PeopleOutlinedIcon, perms: ["clients.view"] },
      { label: "Cases", href: "/cases", icon: GavelOutlinedIcon, perms: ["cases.view"] },
      { label: "Documents", href: "/documents", icon: DescriptionOutlinedIcon, perms: ["documents.view"] },
      { label: "Calendar", href: "/calendar", icon: CalendarMonthOutlinedIcon, perms: ["calendar.view"], badge: "hearings" },
    ],
  },
  {
    id: "finance",
    title: "Finance",
    items: [
      { label: "Billing", href: "/billing", icon: ReceiptLongOutlinedIcon, perms: ["billing.view"], badge: "overdue" },
      { label: "Time Tracking", href: "/time-tracking", icon: TimerOutlinedIcon, perms: ["time.record", "time.view_all"] },
    ],
  },
  {
    id: "firm",
    title: "Firm",
    items: [
      { label: "Staff", href: "/staff", icon: BadgeOutlinedIcon, perms: ["staff.view"] },
      { label: "Audit log", href: "/audit", icon: FactCheckOutlinedIcon, perms: ["audit.view"] },
      { label: "Settings", href: "/settings", icon: SettingsOutlinedIcon, perms: ["settings.view"] },
    ],
  },
];

const ALL_HREFS = SECTIONS.flatMap((s) => s.items.map((i) => i.href)).concat("/settings/security");
const STORAGE_KEY = "lexpro.sidebar.collapsed";

// The most specific matching link wins, so /settings/security doesn't light up Settings.
function activeHref(pathname) {
  return ALL_HREFS.filter((h) => pathname === h || pathname.startsWith(h + "/"))
    .sort((a, b) => b.length - a.length)[0];
}

function readCollapsed() {
  try {
    return JSON.parse(window.localStorage.getItem(STORAGE_KEY) || "{}");
  } catch {
    return {};
  }
}

function NavItem({ item, active, badge, onNavigate }) {
  const Icon = item.icon;
  return (
    <Link href={item.href} onClick={onNavigate} aria-current={active ? "page" : undefined} style={{ textDecoration: "none" }}>
      <Box
        sx={{
          display: "flex", alignItems: "center", gap: 1.25,
          mx: 1.25, px: 1.25, py: 0.8, mb: 0.15, borderRadius: "6px", cursor: "pointer",
          background: active ? "rgba(212, 168, 67, 0.1)" : "transparent",
          borderLeft: active ? "2px solid var(--accent-gold)" : "2px solid transparent",
          transition: "background 0.15s",
          "&:hover": { background: active ? "rgba(212, 168, 67, 0.12)" : "rgba(255,255,255,0.03)" },
          "&:hover .nav-label": { color: active ? "var(--accent-gold)" : "var(--text-primary)" },
        }}
      >
        <Icon sx={{ fontSize: 17, color: active ? "var(--accent-gold)" : "var(--text-muted)", flexShrink: 0 }} />
        <Typography className="nav-label" sx={{
          fontSize: "0.78rem", fontWeight: active ? 600 : 400, flex: 1, minWidth: 0,
          color: active ? "var(--accent-gold)" : "var(--text-secondary)", transition: "color 0.15s",
        }}>
          {item.label}
        </Typography>
        {badge && badge.count > 0 && (
          <Tooltip title={badge.title} placement="right">
            <Typography sx={{
              fontSize: "0.6rem", fontWeight: 600, lineHeight: 1.4, px: 0.7, py: 0.1, borderRadius: "10px",
              color: badge.tone === "alert" ? "var(--accent-red)" : "var(--accent-gold)",
              background: badge.tone === "alert" ? "rgba(231,76,60,0.12)" : "rgba(212,168,67,0.12)",
            }}>
              {badge.count}
            </Typography>
          </Tooltip>
        )}
      </Box>
    </Link>
  );
}

export default function Sidebar({ inDrawer = false, onNavigate }) {
  const router = useRouter();
  const { currentTenant, stats, currentUser, logout, can } = useApp();
  // The sidebar only renders after sign-in, in the browser, so localStorage is available here.
  const [collapsed, setCollapsed] = useState(() => (typeof window === "undefined" ? {} : readCollapsed()));
  const [userMenu, setUserMenu] = useState(null);

  const current = activeHref(router.pathname);
  const sections = useMemo(
    () => SECTIONS
      .map((s) => ({ ...s, items: s.items.filter((i) => !i.perms || i.perms.some((p) => can(p))) }))
      .filter((s) => s.items.length > 0),
    [can],
  );

  if (!currentTenant) return null;

  const badges = {
    overdue: { count: stats?.overdueInvoices || 0, tone: "alert", title: "Overdue fee notes" },
    hearings: { count: stats?.upcomingHearings || 0, tone: "info", title: "Upcoming hearings" },
  };

  const toggle = (id) => {
    setCollapsed((prev) => {
      const next = { ...prev, [id]: !prev[id] };
      try { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next)); } catch { /* private mode */ }
      return next;
    });
  };

  const initialsOf = (text) => (text || "?").split(/\s+/).filter(Boolean).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  const initials = currentUser?.avatar || initialsOf(currentUser?.name);
  const firmMark = currentTenant.logo || initialsOf(currentTenant.name);

  return (
    <Box
      component="nav"
      aria-label="Main"
      sx={{
        width: "var(--sidebar-width)",
        height: "100vh",
        background: "var(--bg-surface)",
        borderRight: "1px solid var(--border)",
        display: "flex",
        flexDirection: "column",
        // Fixed on wide screens; inside a slide-out drawer on phones (see Layout).
        position: inDrawer ? "relative" : "fixed",
        left: 0,
        top: 0,
        zIndex: 100,
      }}
    >
      {/* Brand */}
      <Box sx={{ px: 2.5, pt: 2.5, pb: 1.5 }}>
        <Typography sx={{ fontSize: "1.1rem", fontWeight: 700, color: "var(--accent-gold)", letterSpacing: "-0.02em", lineHeight: 1 }}>
          Lex<span style={{ color: "var(--text-primary)", fontWeight: 600 }}>Pro</span>
        </Typography>
        <Typography sx={{ fontSize: "0.58rem", color: "var(--text-muted)", letterSpacing: "0.12em", textTransform: "uppercase", mt: 0.4 }}>
          Legal Management Suite
        </Typography>
      </Box>

      {/* Firm */}
      <Box sx={{ px: 1.5, pb: 1.5 }}>
        <Box sx={{
          display: "flex", alignItems: "center", gap: 1.25, background: "var(--bg-elevated)",
          borderRadius: "8px", px: 1.25, py: 1, border: "1px solid var(--border)",
        }}>
          <Avatar sx={{ width: 28, height: 28, background: currentTenant.color || "#D4A843", fontSize: "0.6rem", fontWeight: 700 }}>
            {firmMark}
          </Avatar>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography title={currentTenant.name} sx={{ fontSize: "0.75rem", fontWeight: 600, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              {currentTenant.name}
            </Typography>
            <Typography sx={{ fontSize: "0.6rem", color: "var(--text-muted)", textTransform: "capitalize" }}>
              {currentTenant.plan} plan
            </Typography>
          </Box>
        </Box>
      </Box>
      <Divider />

      {/* Sections */}
      <Box sx={{ flex: 1, py: 1, overflowY: "auto" }}>
        {sections.map((section) => {
          const holdsCurrent = section.items.some((i) => i.href === current);
          const open = !section.title || holdsCurrent || !collapsed[section.id];
          return (
            <Box key={section.id} sx={{ mb: section.title ? 1 : 1.25 }}>
              {section.title && (
                <Box
                  component="button"
                  type="button"
                  onClick={() => !holdsCurrent && toggle(section.id)}
                  aria-expanded={open}
                  aria-controls={`nav-${section.id}`}
                  sx={{
                    display: "flex", alignItems: "center", width: "calc(100% - 20px)", mx: 1.25, px: 1.25, py: 0.6,
                    background: "none", border: "none", borderRadius: "6px", font: "inherit", textAlign: "left",
                    cursor: holdsCurrent ? "default" : "pointer",
                    "&:hover .chev": { opacity: holdsCurrent ? 0 : 1 },
                    "&:focus-visible": { outline: "1px solid var(--accent-gold-dim)" },
                  }}
                >
                  <Typography sx={{ fontSize: "0.6rem", fontWeight: 600, letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--text-muted)", flex: 1 }}>
                    {section.title}
                  </Typography>
                  <KeyboardArrowDownIcon className="chev" sx={{
                    fontSize: 14, color: "var(--text-muted)", opacity: open ? 0 : 1, transition: "transform 0.15s, opacity 0.15s",
                    transform: open ? "none" : "rotate(-90deg)",
                  }} />
                </Box>
              )}
              <Box id={`nav-${section.id}`} hidden={!open}>
                {section.items.map((item) => (
                  <NavItem key={item.href} item={item} active={item.href === current}
                    badge={item.badge ? badges[item.badge] : null} onNavigate={onNavigate} />
                ))}
              </Box>
            </Box>
          );
        })}
      </Box>

      {/* You */}
      <Divider />
      {currentUser && (
        <Box sx={{ px: 1.5, py: 1.25, display: "flex", alignItems: "center", gap: 1.25 }}>
          <Avatar sx={{ width: 30, height: 30, background: "var(--accent-gold)", color: "#000", fontSize: "0.65rem", fontWeight: 700 }}>
            {initials}
          </Avatar>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography sx={{ fontSize: "0.75rem", fontWeight: 600, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              {currentUser.name}
            </Typography>
            <Typography sx={{ fontSize: "0.6rem", color: "var(--text-muted)" }}>{currentUser.role}</Typography>
          </Box>
          <Tooltip title="Account">
            <IconButton size="small" aria-label="Account menu" aria-haspopup="menu" onClick={(e) => setUserMenu(e.currentTarget)}
              sx={{ color: "var(--text-muted)", "&:hover": { color: "var(--text-primary)" } }}>
              <MoreVertIcon sx={{ fontSize: 18 }} />
            </IconButton>
          </Tooltip>
          <Menu anchorEl={userMenu} open={Boolean(userMenu)} onClose={() => setUserMenu(null)}
            anchorOrigin={{ vertical: "top", horizontal: "right" }} transformOrigin={{ vertical: "bottom", horizontal: "right" }}
            PaperProps={{ sx: { minWidth: 230 } }}>
            <MenuItem onClick={() => { setUserMenu(null); onNavigate?.(); router.push("/settings/security"); }} sx={{ gap: 1.25, py: 1 }}>
              <ShieldOutlinedIcon sx={{ fontSize: 17, color: "var(--text-muted)" }} />
              <Typography sx={{ fontSize: "0.8rem" }}>Security &amp; two-step verification</Typography>
            </MenuItem>
            <Divider />
            <MenuItem onClick={() => { setUserMenu(null); logout(); }} sx={{ gap: 1.25, py: 1, "&:hover": { color: "#E74C3C" } }}>
              <LogoutOutlinedIcon sx={{ fontSize: 17, color: "inherit" }} />
              <Typography sx={{ fontSize: "0.8rem" }}>Sign out</Typography>
            </MenuItem>
          </Menu>
        </Box>
      )}
    </Box>
  );
}
