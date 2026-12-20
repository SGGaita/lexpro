import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Alert, Box, Button, Checkbox, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  Divider, Drawer, FormControlLabel, IconButton, InputAdornment, LinearProgress, MenuItem, TextField, Tooltip,
  Typography, useMediaQuery,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import CloseIcon from "@mui/icons-material/Close";
import DeleteOutlinedIcon from "@mui/icons-material/DeleteOutlined";
import PictureAsPdfIcon from "@mui/icons-material/PictureAsPdf";
import SearchIcon from "@mui/icons-material/Search";
import Layout from "../../components/Layout";
import StatCard from "../../components/StatCard";
import Can from "../../components/Can";
import api from "../../lib/api";
import { useApp } from "../../context/AppContext";

const kes = (n) => new Intl.NumberFormat("en-KE", { style: "currency", currency: "KES", minimumFractionDigits: 2 }).format(n || 0);
const kesC = (n) => new Intl.NumberFormat("en-KE", { style: "currency", currency: "KES", notation: "compact", maximumFractionDigits: 1 }).format(n || 0);
const day = (d) => (d ? new Date(d + (String(d).endsWith("Z") ? "" : "Z")).toLocaleDateString("en-KE", { day: "numeric", month: "short", year: "numeric" }) : "—");
const isoDay = (d) => (d ? String(d).slice(0, 10) : "");
const round2 = (n) => Math.round((Number(n) + Number.EPSILON) * 100) / 100;

const STATUS = {
  Paid: { color: "#2ECC71" }, Pending: { color: "#F39C12" }, Overdue: { color: "#E74C3C" },
  Partial: { color: "#4A90D9" }, Void: { color: "#8B9BB4" },
};
const FILTERS = ["All", "Unpaid", "Overdue", "Partial", "Paid", "Void"];
const METHODS = ["M-Pesa", "Bank transfer", "Cheque", "Cash", "Card", "Other"];
const VAT = 16;

function StatusChip({ status }) {
  const c = STATUS[status]?.color || "#8B9BB4";
  return <Chip label={status} size="small" sx={{ height: 20, fontSize: "0.65rem", fontWeight: 600, color: c, background: `${c}1F`, border: "none" }} />;
}

// ─── Create / edit fee note ───────────────────────────────────────────────────

const blankLine = () => ({ description: "", hours: 1, rate: "", case_id: "" });

function FeeNoteDialog({ open, onClose, onSaved, editing }) {
  const { tenantData } = useApp();
  const locked = editing && editing.paid > 0; // amounts are fixed once money has come in
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const fullScreen = useMediaQuery("(max-width:600px)");

  useEffect(() => {
    if (!open) return;
    setError("");
    setForm(editing ? {
      client_id: editing.client_id || "", due: isoDay(editing.due), notes: editing.notes || "",
      vat: Number(editing.vat_rate) > 0,
      items: editing.items.map((i) => ({ description: i.description || "", hours: i.hours, rate: i.rate, case_id: i.case_id || "" })),
    } : {
      client_id: "", due: isoDay(new Date(Date.now() + 30 * 864e5).toISOString()), notes: "", vat: true, items: [blankLine()],
    });
  }, [open, editing]);

  const totals = useMemo(() => {
    if (!form) return { subtotal: 0, vat: 0, total: 0 };
    const subtotal = form.items.reduce((s, i) => s + round2((Number(i.hours) || 0) * (Number(i.rate) || 0)), 0);
    const vat = form.vat ? round2(subtotal * VAT / 100) : 0;
    return { subtotal, vat, total: subtotal + vat };
  }, [form]);

  if (!form) return null;
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const setLine = (i, k) => (e) => setForm((f) => ({ ...f, items: f.items.map((l, j) => (j === i ? { ...l, [k]: e.target.value } : l)) }));
  const cases = (tenantData.cases || []).filter((c) => !form.client_id || c.client_id === form.client_id);

  const save = async () => {
    setError("");
    if (form.items.some((l) => !l.description.trim() || !(Number(l.hours) > 0) || l.rate === "" || Number(l.rate) < 0)) {
      setError("Every line needs a description, hours or quantity above 0, and a rate.");
      return;
    }
    setSaving(true);
    try {
      const payload = {
        client_id: form.client_id || null,
        due: form.due ? `${form.due}T00:00:00` : null,
        notes: form.notes || null,
      };
      if (!locked) {
        payload.vat_rate = form.vat ? VAT : 0;
        payload.items = form.items.map((l) => ({
          description: l.description.trim(), hours: Number(l.hours), rate: Number(l.rate), case_id: l.case_id || null,
        }));
      }
      const saved = editing ? await api.billing.update(editing.id, payload) : await api.billing.create(payload);
      onSaved(saved);
      onClose();
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="md" fullScreen={fullScreen}>
      <DialogTitle sx={{ fontWeight: 600 }}>{editing ? `Edit ${editing.number}` : "New fee note"}</DialogTitle>
      <DialogContent dividers>
        <Box sx={{ display: "flex", gap: 1.5, flexWrap: "wrap", mb: 2 }}>
          <TextField select size="small" label="Client" value={form.client_id} onChange={set("client_id")} sx={{ flex: "1 1 240px" }}>
            <MenuItem value="">No client</MenuItem>
            {(tenantData.clients || []).map((c) => <MenuItem key={c.id} value={c.id}>{c.name}</MenuItem>)}
          </TextField>
          <TextField type="date" size="small" label="Due" value={form.due} onChange={set("due")}
            InputLabelProps={{ shrink: true }} sx={{ flex: "0 1 180px" }} />
        </Box>

        {locked && (
          <Alert severity="info" sx={{ mb: 2, fontSize: "0.8rem" }}>
            Payments have been recorded, so the amounts can't change. To correct them, remove the payments and void this fee note, then raise a new one.
          </Alert>
        )}

        <Typography sx={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-muted)", mb: 1 }}>LINES</Typography>
        {form.items.map((l, i) => (
          <Box key={i} sx={{ display: "flex", gap: 1, flexWrap: "wrap", alignItems: "flex-start", mb: 1.25,
            pb: 1.25, borderBottom: { xs: "1px solid var(--border)", sm: "none" } }}>
            <TextField size="small" label="Description" value={l.description} onChange={setLine(i, "description")}
              disabled={locked} sx={{ flex: "3 1 220px" }} />
            <TextField size="small" label="Hrs / qty" type="number" value={l.hours} onChange={setLine(i, "hours")}
              disabled={locked} inputProps={{ min: 0, step: 0.1 }} sx={{ flex: "0 1 90px" }} />
            <TextField size="small" label="Rate" type="number" value={l.rate} onChange={setLine(i, "rate")}
              disabled={locked} inputProps={{ min: 0, step: 0.01 }} sx={{ flex: "1 1 120px" }}
              InputProps={{ startAdornment: <InputAdornment position="start">KES</InputAdornment> }} />
            <TextField select size="small" label="Matter" value={l.case_id} onChange={setLine(i, "case_id")}
              disabled={locked} sx={{ flex: "1 1 160px" }}>
              <MenuItem value="">—</MenuItem>
              {cases.map((c) => <MenuItem key={c.id} value={c.id}>{c.title}</MenuItem>)}
            </TextField>
            <Typography sx={{ flex: "0 0 110px", textAlign: "right", fontSize: "0.85rem", pt: 1 }}>
              {kes(round2((Number(l.hours) || 0) * (Number(l.rate) || 0)))}
            </Typography>
            {!locked && (
              <IconButton size="small" aria-label="Remove line" disabled={form.items.length === 1}
                onClick={() => setForm((f) => ({ ...f, items: f.items.filter((_, j) => j !== i) }))} sx={{ mt: 0.5 }}>
                <DeleteOutlinedIcon fontSize="small" />
              </IconButton>
            )}
          </Box>
        ))}
        {!locked && (
          <Button size="small" startIcon={<AddIcon />} onClick={() => setForm((f) => ({ ...f, items: [...f.items, blankLine()] }))}
            sx={{ textTransform: "none", mb: 2 }}>Add line</Button>
        )}

        <Box sx={{ display: "flex", gap: 2, flexWrap: "wrap", justifyContent: "space-between", alignItems: "flex-start" }}>
          <TextField size="small" label="Notes on the fee note" multiline minRows={2} value={form.notes} onChange={set("notes")}
            placeholder="e.g. Pay via M-Pesa Paybill 123456, account = fee note number" sx={{ flex: "1 1 280px" }} />
          <Box sx={{ minWidth: 240, fontSize: "0.85rem" }}>
            <FormControlLabel disabled={locked} control={<Checkbox size="small" checked={form.vat}
              onChange={(e) => setForm((f) => ({ ...f, vat: e.target.checked }))} />}
              label={<Typography sx={{ fontSize: "0.85rem" }}>Charge VAT ({VAT}%)</Typography>} />
            {[["Subtotal", totals.subtotal], [`VAT ${form.vat ? VAT : 0}%`, totals.vat]].map(([k, v]) => (
              <Box key={k} sx={{ display: "flex", justifyContent: "space-between" }}><span>{k}</span><span>{kes(v)}</span></Box>
            ))}
            <Box sx={{ display: "flex", justifyContent: "space-between", fontWeight: 700, mt: 0.5, pt: 0.5, borderTop: "1px solid var(--border)" }}>
              <span>Total</span><span>{kes(totals.total)}</span>
            </Box>
          </Box>
        </Box>
        {error && <Alert severity="error" sx={{ mt: 2, fontSize: "0.8rem" }}>{error}</Alert>}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} sx={{ textTransform: "none" }}>Cancel</Button>
        <Button variant="contained" onClick={save} disabled={saving} sx={{ textTransform: "none" }}>
          {saving ? <CircularProgress size={16} /> : editing ? "Save changes" : "Raise fee note"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

// ─── Detail panel: payments, void, PDF ────────────────────────────────────────

function NoteDetail({ noteId, onClose, onChanged, onEdit }) {
  const { can } = useApp();
  const [note, setNote] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [payment, setPayment] = useState({ amount: "", method: "M-Pesa", reference: "", paid_on: "" });
  const [voiding, setVoiding] = useState(false);
  const [reason, setReason] = useState("");
  const narrow = useMediaQuery("(max-width:600px)");

  const load = useCallback(async () => {
    if (!noteId) return;
    try {
      const n = await api.billing.get(noteId);
      setNote(n);
      setPayment((p) => ({ ...p, amount: n.balance > 0 ? String(n.balance) : "" }));
    } catch (e) {
      setError(e.message);
    }
  }, [noteId]);

  useEffect(() => { setNote(null); setError(""); setVoiding(false); setReason(""); load(); }, [load]);

  const act = async (fn) => {
    setBusy(true); setError("");
    try {
      const n = await fn();
      if (n) { setNote(n); onChanged(n); setPayment((p) => ({ ...p, amount: n.balance > 0 ? String(n.balance) : "", reference: "" })); }
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  const recordPayment = (e) => {
    e.preventDefault();
    act(() => api.billing.pay(note.id, {
      amount: Number(payment.amount), method: payment.method, reference: payment.reference || null,
      paid_on: payment.paid_on ? `${payment.paid_on}T00:00:00` : null,
    }));
  };

  const isVoid = note?.status === "Void";
  return (
    <Drawer anchor="right" open={Boolean(noteId)} onClose={onClose}
      PaperProps={{ sx: { width: narrow ? "100%" : 520, background: "var(--bg-surface)", p: { xs: 2, sm: 3 } } }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, mb: 2 }}>
        <Typography sx={{ fontWeight: 700, fontSize: "1.05rem", flex: 1 }}>{note?.number || "Fee note"}</Typography>
        {note && <StatusChip status={note.status} />}
        <IconButton size="small" onClick={onClose} aria-label="Close"><CloseIcon fontSize="small" /></IconButton>
      </Box>
      {error && <Alert severity="error" sx={{ mb: 2, fontSize: "0.8rem" }}>{error}</Alert>}
      {!note ? <CircularProgress size={22} /> : (
        <>
          <Typography sx={{ fontSize: "0.85rem", mb: 0.5 }}><b>{note.client_name || "No client"}</b></Typography>
          <Typography sx={{ fontSize: "0.75rem", color: "var(--text-muted)", mb: 2 }}>
            Issued {day(note.issued)} · Due {day(note.due)}
          </Typography>
          {isVoid && (
            <Alert severity="warning" sx={{ mb: 2, fontSize: "0.8rem" }}>
              Voided {day(note.voided_at)}: {note.void_reason}
            </Alert>
          )}

          <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap", mb: 2 }}>
            <Button size="small" variant="outlined" startIcon={<PictureAsPdfIcon />} disabled={busy}
              onClick={() => act(async () => { await api.billing.openPdf(note.id); return null; })} sx={{ textTransform: "none" }}>
              PDF / print
            </Button>
            {!isVoid && can("billing.edit") && (
              <Button size="small" variant="outlined" onClick={() => onEdit(note)} sx={{ textTransform: "none" }}>Edit</Button>
            )}
            {!isVoid && can("billing.edit") && (
              <Tooltip title={note.paid > 0 ? "Remove the payments first" : ""}>
                <span>
                  <Button size="small" color="error" disabled={note.paid > 0} onClick={() => setVoiding(true)} sx={{ textTransform: "none" }}>
                    Void
                  </Button>
                </span>
              </Tooltip>
            )}
          </Box>

          {voiding && (
            <Box sx={{ border: "1px solid rgba(231,76,60,0.4)", borderRadius: "10px", p: 1.5, mb: 2 }}>
              <Typography sx={{ fontSize: "0.8rem", mb: 1 }}>
                Voiding keeps the fee note on record, marked void. It can't be undone.
              </Typography>
              <TextField size="small" fullWidth label="Reason" value={reason} onChange={(e) => setReason(e.target.value)}
                placeholder="e.g. Raised against the wrong client" sx={{ mb: 1 }} />
              <Box sx={{ display: "flex", gap: 1 }}>
                <Button size="small" variant="contained" color="error" disabled={busy || reason.trim().length < 3}
                  onClick={() => act(async () => { const n = await api.billing.void(note.id, reason.trim()); setVoiding(false); return n; })}
                  sx={{ textTransform: "none" }}>Void fee note</Button>
                <Button size="small" onClick={() => setVoiding(false)} sx={{ textTransform: "none" }}>Cancel</Button>
              </Box>
            </Box>
          )}

          <Box sx={{ border: "1px solid var(--border)", borderRadius: "10px", mb: 2 }}>
            {note.items.map((i) => (
              <Box key={i.id} sx={{ display: "flex", gap: 1, px: 1.5, py: 1, borderBottom: "1px solid var(--border)", fontSize: "0.82rem" }}>
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  {i.description}
                  <Typography sx={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>{i.hours} × {kes(i.rate)}</Typography>
                </Box>
                <span>{kes(i.amount)}</span>
              </Box>
            ))}
            <Box sx={{ px: 1.5, py: 1, fontSize: "0.82rem" }}>
              {[["Subtotal", note.subtotal], [`VAT ${Number(note.vat_rate)}%`, note.vat_amount], ["Total", note.amount], ["Paid", note.paid]].map(([k, v]) => (
                <Box key={k} sx={{ display: "flex", justifyContent: "space-between", fontWeight: k === "Total" ? 700 : 400 }}><span>{k}</span><span>{kes(v)}</span></Box>
              ))}
              <Box sx={{ display: "flex", justifyContent: "space-between", fontWeight: 700, color: "var(--accent-gold)", mt: 0.5 }}>
                <span>Balance</span><span>{kes(note.balance)}</span>
              </Box>
            </Box>
          </Box>

          <Typography sx={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-muted)", mb: 1 }}>PAYMENTS</Typography>
          {!note.payments.length && <Typography sx={{ fontSize: "0.8rem", color: "var(--text-muted)", mb: 1.5 }}>None yet.</Typography>}
          {note.payments.map((p) => (
            <Box key={p.id} sx={{ display: "flex", alignItems: "center", gap: 1, py: 0.75, borderBottom: "1px solid var(--border)", fontSize: "0.8rem" }}>
              <Box sx={{ flex: 1, minWidth: 0 }}>
                {kes(p.amount)} · {p.method}{p.reference ? ` · ${p.reference}` : ""}
                <Typography sx={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>
                  {day(p.paid_on)}{p.recorded_by ? ` · recorded by ${p.recorded_by}` : ""}
                </Typography>
              </Box>
              {!isVoid && can("billing.edit") && (
                <Tooltip title="Remove (recorded in error)">
                  <IconButton size="small" disabled={busy} aria-label="Remove payment"
                    onClick={() => window.confirm(`Remove the ${kes(p.amount)} payment? The audit log keeps a record.`)
                      && act(() => api.billing.removePayment(note.id, p.id))}>
                    <DeleteOutlinedIcon fontSize="small" />
                  </IconButton>
                </Tooltip>
              )}
            </Box>
          ))}

          {!isVoid && note.balance > 0 && can("billing.edit") && (
            <Box component="form" onSubmit={recordPayment} sx={{ mt: 2, display: "flex", gap: 1, flexWrap: "wrap" }}>
              <TextField size="small" label="Amount" type="number" required value={payment.amount}
                onChange={(e) => setPayment((p) => ({ ...p, amount: e.target.value }))}
                inputProps={{ min: 0.01, step: 0.01, max: note.balance }} sx={{ flex: "1 1 130px" }} />
              <TextField select size="small" label="Method" value={payment.method}
                onChange={(e) => setPayment((p) => ({ ...p, method: e.target.value }))} sx={{ flex: "1 1 130px" }}>
                {METHODS.map((m) => <MenuItem key={m} value={m}>{m}</MenuItem>)}
              </TextField>
              <TextField size="small" label={payment.method === "M-Pesa" ? "M-Pesa code" : "Reference"} value={payment.reference}
                onChange={(e) => setPayment((p) => ({ ...p, reference: e.target.value }))} sx={{ flex: "1 1 140px" }} />
              <TextField size="small" type="date" label="Received" value={payment.paid_on} InputLabelProps={{ shrink: true }}
                onChange={(e) => setPayment((p) => ({ ...p, paid_on: e.target.value }))} sx={{ flex: "1 1 140px" }} />
              <Button type="submit" variant="contained" disabled={busy} sx={{ textTransform: "none", flex: { xs: "1 1 100%", sm: "0 0 auto" } }}>
                Record payment
              </Button>
            </Box>
          )}
        </>
      )}
    </Drawer>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function Billing() {
  const { refreshAll } = useApp();
  const [filter, setFilter] = useState("All");
  const [search, setSearch] = useState("");
  const [notes, setNotes] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [dialog, setDialog] = useState({ open: false, editing: null });
  const [openId, setOpenId] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = { limit: 200 };
      if (filter !== "All") params.status = filter;
      if (search.trim()) params.search = search.trim();
      const [list, s] = await Promise.all([api.billing.page(params), api.billing.summary()]);
      setNotes(list.items);
      setSummary(s);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [filter, search]);

  useEffect(() => {
    const t = setTimeout(load, search ? 300 : 0);
    return () => clearTimeout(t);
  }, [load, search]);

  const changed = () => { load(); refreshAll(); };

  return (
    <Layout title="Billing" requireAny={["billing.view"]}>
      <Box sx={{ display: "flex", gap: 1.25, mb: 2, flexWrap: "wrap" }}>
        <StatCard label="Billed" value={kesC(summary?.billed)} />
        <StatCard label="Collected" value={kesC(summary?.collected)} sub={`${summary?.collection_rate ?? 0}% collection rate`} accent="var(--accent-green)" />
        <StatCard label="Outstanding" value={kesC(summary?.outstanding)} />
        <StatCard label="Overdue" value={summary?.overdue_count ?? 0} sub={`${kesC(summary?.overdue_amount)} past due`} accent="var(--accent-red)" />
      </Box>
      {summary?.billed > 0 && (
        <LinearProgress variant="determinate" value={Math.min(100, summary.collection_rate)} sx={{ height: 6, borderRadius: 3, mb: 2.5 }} />
      )}

      <Box sx={{ display: "flex", alignItems: "center", gap: 1, mb: 2, flexWrap: "wrap" }}>
        {FILTERS.map((f) => (
          <Chip key={f} label={f} size="small" onClick={() => setFilter(f)}
            sx={{ fontSize: "0.72rem", cursor: "pointer",
              background: filter === f ? "rgba(212,168,67,0.15)" : "var(--bg-card)",
              color: filter === f ? "var(--accent-gold)" : "var(--text-secondary)",
              border: filter === f ? "1px solid var(--accent-gold)" : "1px solid var(--border)" }} />
        ))}
        <TextField size="small" placeholder="Number or client" value={search} onChange={(e) => setSearch(e.target.value)}
          InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }}
          sx={{ flex: { xs: "1 1 100%", sm: "0 1 220px" }, ml: { sm: "auto" } }} />
        <Can perm="billing.create">
          <Button variant="contained" size="small" startIcon={<AddIcon />} onClick={() => setDialog({ open: true, editing: null })}
            sx={{ textTransform: "none", flex: { xs: "1 1 100%", sm: "0 0 auto" } }}>
            New fee note
          </Button>
        </Can>
      </Box>

      {error && <Alert severity="error" sx={{ mb: 2, fontSize: "0.8rem" }}>{error}</Alert>}

      <Box sx={{ background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: "12px", overflow: "hidden" }}>
        <Box sx={{ display: { xs: "none", md: "grid" }, gridTemplateColumns: "130px 1fr 110px 110px 130px 130px 90px", gap: 1,
          px: 2, py: 1.25, borderBottom: "1px solid var(--border)", fontSize: "0.7rem", color: "var(--text-muted)", fontWeight: 600 }}>
          <span>NUMBER</span><span>CLIENT</span><span>ISSUED</span><span>DUE</span>
          <span style={{ textAlign: "right" }}>TOTAL</span><span style={{ textAlign: "right" }}>BALANCE</span><span>STATUS</span>
        </Box>
        {loading && <LinearProgress />}
        {!loading && !notes.length && (
          <Typography sx={{ p: 3, textAlign: "center", fontSize: "0.85rem", color: "var(--text-muted)" }}>
            No fee notes {filter !== "All" ? `marked ${filter.toLowerCase()}` : "yet"}.
          </Typography>
        )}
        {notes.map((n) => (
          <Box key={n.id} role="button" tabIndex={0} onClick={() => setOpenId(n.id)}
            onKeyDown={(e) => (e.key === "Enter" ? setOpenId(n.id) : null)}
            sx={{ display: "grid", cursor: "pointer", px: 2, py: 1.25, gap: { xs: 0.25, md: 1 }, alignItems: "center",
              gridTemplateColumns: { xs: "1fr auto", md: "130px 1fr 110px 110px 130px 130px 90px" },
              borderBottom: "1px solid var(--border)", fontSize: "0.82rem",
              opacity: n.status === "Void" ? 0.6 : 1, "&:hover": { background: "rgba(212,168,67,0.04)" } }}>
            <Box sx={{ fontWeight: 600 }}>{n.number}</Box>
            <Box sx={{ display: { xs: "block", md: "none" }, textAlign: "right" }}><StatusChip status={n.status} /></Box>
            <Box sx={{ color: "var(--text-secondary)", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {n.client_name || "—"}
            </Box>
            <Box sx={{ display: { xs: "none", md: "block" } }}>{day(n.issued)}</Box>
            <Box sx={{ display: { xs: "none", md: "block" }, color: n.status === "Overdue" ? "#E74C3C" : "inherit" }}>{day(n.due)}</Box>
            <Box sx={{ textAlign: "right" }}>{kes(n.amount)}</Box>
            <Box sx={{ textAlign: "right", fontWeight: 600, display: { xs: "none", md: "block" } }}>{kes(n.balance)}</Box>
            <Box sx={{ display: { xs: "none", md: "block" } }}><StatusChip status={n.status} /></Box>
          </Box>
        ))}
      </Box>

      <FeeNoteDialog open={dialog.open} editing={dialog.editing} onClose={() => setDialog({ open: false, editing: null })}
        onSaved={(n) => { changed(); setOpenId(n.id); }} />
      <NoteDetail noteId={openId} onClose={() => setOpenId(null)} onChanged={changed}
        onEdit={(n) => setDialog({ open: true, editing: n })} />
    </Layout>
  );
}
