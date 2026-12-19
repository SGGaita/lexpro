import { useCallback, useEffect, useState } from "react";
import {
  Alert, Box, Button, Chip, CircularProgress, Collapse, MenuItem, TextField, Typography,
} from "@mui/material";
import DownloadIcon from "@mui/icons-material/Download";
import Layout from "../../components/Layout";
import api from "../../lib/api";
import { useApp } from "../../context/AppContext";

const PAGE = 50;

const ENTITY_TYPES = [
  ["", "All records"], ["client", "Clients"], ["case", "Matters"], ["invoice", "Fee notes"],
  ["invoice_item", "Fee note lines"], ["document", "Documents"], ["event", "Calendar"],
  ["time_entry", "Time"], ["kyc", "KYC"], ["staff", "Staff"], ["firm", "Firm profile"], ["storage", "Storage"],
];
const ACTIONS = [["", "All actions"], ["create", "Created"], ["update", "Changed"], ["delete", "Deleted"],
  ["download", "Downloaded"], ["view", "Viewed"]];
const ACTION_STYLE = {
  create: { label: "Created", color: "#2ECC71" },
  update: { label: "Changed", color: "#4A90D9" },
  delete: { label: "Deleted", color: "#E74C3C" },
  download: { label: "Downloaded", color: "#D4A843" },
  view: { label: "Viewed", color: "#8B9BB4" },
};
const TYPE_LABEL = Object.fromEntries(ENTITY_TYPES.filter(([k]) => k));

const fieldSx = { minWidth: { xs: "100%", sm: 160 }, flex: { xs: "1 1 100%", sm: "0 1 auto" } };

function show(v) {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return String(v);
}

function Changes({ event }) {
  const entries = Object.entries(event.changes || {});
  if (!entries.length) return null;
  const isUpdate = event.action === "update";
  return (
    <Box component="dl" sx={{ m: 0, mt: 1, display: "grid", gridTemplateColumns: { xs: "1fr", sm: "180px 1fr" }, gap: 0.5,
      fontSize: "0.75rem" }}>
      {entries.map(([field, val]) => (
        <Box key={field} sx={{ display: "contents" }}>
          <Box component="dt" sx={{ color: "var(--text-muted)", fontFamily: "monospace" }}>{field}</Box>
          <Box component="dd" sx={{ m: 0, wordBreak: "break-word", mb: { xs: 0.75, sm: 0 } }}>
            {isUpdate && Array.isArray(val) ? (
              <>
                <Box component="span" sx={{ color: "#E74C3C", textDecoration: "line-through" }}>{show(val[0])}</Box>
                {" → "}
                <Box component="span" sx={{ color: "#2ECC71" }}>{show(val[1])}</Box>
              </>
            ) : show(val)}
          </Box>
        </Box>
      ))}
    </Box>
  );
}

function EventCard({ event }) {
  const [open, setOpen] = useState(false);
  const style = ACTION_STYLE[event.action] || { label: event.action, color: "#8B9BB4" };
  const hasChanges = event.changes && Object.keys(event.changes).length > 0;
  const when = new Date(event.created_at + "Z");
  return (
    <Box sx={{ borderBottom: "1px solid var(--border)", py: 1.5, px: { xs: 1.5, sm: 2 } }}>
      <Box sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: "wrap" }}>
        <Chip label={style.label} size="small"
          sx={{ height: 20, fontSize: "0.65rem", fontWeight: 600, color: style.color,
            background: `${style.color}1F`, border: "none" }} />
        <Typography sx={{ fontSize: "0.82rem", fontWeight: 600, minWidth: 0, wordBreak: "break-word" }}>
          {TYPE_LABEL[event.entity_type] || event.entity_type}
          {event.entity_label ? `: ${event.entity_label}` : ""}
        </Typography>
        <Box sx={{ flex: 1 }} />
        <Typography sx={{ fontSize: "0.72rem", color: "var(--text-muted)", whiteSpace: "nowrap" }}
          title={when.toISOString()}>
          {when.toLocaleString("en-KE", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })}
        </Typography>
      </Box>
      <Typography sx={{ fontSize: "0.75rem", color: "var(--text-secondary)", mt: 0.5 }}>
        {event.user_name || "System"}{event.ip_address ? ` · ${event.ip_address}` : ""}
      </Typography>
      {hasChanges && (
        <>
          <Button size="small" onClick={() => setOpen(!open)}
            sx={{ textTransform: "none", fontSize: "0.72rem", p: 0, mt: 0.5, minWidth: 0 }}>
            {open ? "Hide details" : `Show details (${Object.keys(event.changes).length})`}
          </Button>
          <Collapse in={open} unmountOnExit><Changes event={event} /></Collapse>
        </>
      )}
    </Box>
  );
}

export default function AuditLog() {
  const { tenantData } = useApp();
  const [filters, setFilters] = useState({ user_id: "", entity_type: "", action: "", date_from: "", date_to: "" });
  const [events, setEvents] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async (skip = 0) => {
    setLoading(true);
    setError("");
    try {
      const { items, total: t } = await api.audit.list({ ...filters, skip, limit: PAGE });
      setEvents((prev) => (skip ? [...prev, ...items] : items));
      setTotal(t);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => { load(0); }, [load]);

  const set = (key) => (e) => setFilters((f) => ({ ...f, [key]: e.target.value }));
  const exportCsv = async () => {
    setExporting(true);
    try { await api.audit.exportCsv(filters); } catch (e) { setError(e.message); } finally { setExporting(false); }
  };

  return (
    <Layout title="Audit log" requireAny={["audit.view"]}>
      <Typography sx={{ fontSize: "0.8rem", color: "var(--text-muted)", mb: 2, maxWidth: 720 }}>
        Every change to client data, with who made it and from where. Entries can't be edited or deleted.
      </Typography>

      <Box sx={{ display: "flex", gap: 1.25, flexWrap: "wrap", alignItems: "center", mb: 2 }}>
        <TextField select size="small" label="Person" value={filters.user_id} onChange={set("user_id")} sx={fieldSx}>
          <MenuItem value="">Everyone</MenuItem>
          {(tenantData.staff || []).map((u) => <MenuItem key={u.id} value={u.id}>{u.name}</MenuItem>)}
        </TextField>
        <TextField select size="small" label="Record" value={filters.entity_type} onChange={set("entity_type")} sx={fieldSx}>
          {ENTITY_TYPES.map(([v, l]) => <MenuItem key={v} value={v}>{l}</MenuItem>)}
        </TextField>
        <TextField select size="small" label="Action" value={filters.action} onChange={set("action")} sx={fieldSx}>
          {ACTIONS.map(([v, l]) => <MenuItem key={v} value={v}>{l}</MenuItem>)}
        </TextField>
        <TextField type="date" size="small" label="From" value={filters.date_from} onChange={set("date_from")}
          InputLabelProps={{ shrink: true }} sx={fieldSx} />
        <TextField type="date" size="small" label="To" value={filters.date_to} onChange={set("date_to")}
          InputLabelProps={{ shrink: true }} sx={fieldSx} />
        <Box sx={{ flex: 1, display: { xs: "none", md: "block" } }} />
        <Button variant="outlined" size="small" startIcon={exporting ? <CircularProgress size={14} /> : <DownloadIcon />}
          onClick={exportCsv} disabled={exporting} sx={{ textTransform: "none", width: { xs: "100%", sm: "auto" } }}>
          Export CSV
        </Button>
      </Box>

      {error && <Alert severity="error" sx={{ mb: 2, fontSize: "0.8rem" }}>{error}</Alert>}

      <Box sx={{ background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: "12px", overflow: "hidden" }}>
        <Box sx={{ px: 2, py: 1.25, borderBottom: "1px solid var(--border)" }}>
          <Typography sx={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
            {loading && !events.length ? "Loading…" : `${total.toLocaleString()} ${total === 1 ? "entry" : "entries"}`}
          </Typography>
        </Box>
        {!loading && !events.length && (
          <Typography sx={{ p: 3, fontSize: "0.85rem", color: "var(--text-muted)", textAlign: "center" }}>
            Nothing recorded for these filters.
          </Typography>
        )}
        {events.map((e) => <EventCard key={e.id} event={e} />)}
        {events.length < total && (
          <Box sx={{ p: 1.5, textAlign: "center" }}>
            <Button onClick={() => load(events.length)} disabled={loading} sx={{ textTransform: "none" }}>
              {loading ? <CircularProgress size={16} /> : `Show more (${total - events.length} left)`}
            </Button>
          </Box>
        )}
      </Box>
    </Layout>
  );
}
