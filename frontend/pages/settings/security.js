import { useEffect, useState } from "react";
import { useRouter } from "next/router";
import QRCode from "qrcode";
import {
  Alert, Box, Button, Checkbox, CircularProgress, FormControlLabel, TextField, Typography,
} from "@mui/material";
import ShieldIcon from "@mui/icons-material/Shield";
import Layout from "../../components/Layout";
import api from "../../lib/api";
import { useApp } from "../../context/AppContext";

const card = {
  background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: "14px",
  p: { xs: 2, sm: 3 }, mb: 2.5, maxWidth: 640,
};
const muted = { fontSize: "0.8rem", color: "var(--text-muted)" };

function CodeField({ value, onChange, label = "6-digit code", ...rest }) {
  return (
    <TextField
      label={label} size="small" value={value} required autoComplete="one-time-code"
      onChange={(e) => onChange(e.target.value.replace(/\D/g, "").slice(0, 6))}
      inputProps={{ inputMode: "numeric", pattern: "[0-9]{6}", maxLength: 6 }}
      sx={{ width: { xs: "100%", sm: 180 }, "& input": { letterSpacing: "0.35em" } }}
      {...rest}
    />
  );
}

function RecoveryCodes({ codes, onDone, doneLabel }) {
  const [saved, setSaved] = useState(false);
  const text = `LexPro recovery codes\nEach code works once.\n\n${codes.join("\n")}\n`;
  const download = () => {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "lexpro-recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <Box>
      <Typography sx={{ fontWeight: 600, mb: 0.5 }}>Save your recovery codes</Typography>
      <Typography sx={{ ...muted, mb: 2 }}>
        If you lose your phone, each of these codes lets you sign in once. Keep them somewhere
        safe, like a password manager. You won't see them again.
      </Typography>
      <Box sx={{
        display: "grid", gridTemplateColumns: { xs: "1fr 1fr", sm: "repeat(5, 1fr)" }, gap: 1, mb: 2,
        fontFamily: "monospace", fontSize: "0.85rem", background: "var(--bg-elevated)",
        border: "1px solid var(--border)", borderRadius: "10px", p: 2,
      }}>
        {codes.map((c) => <span key={c}>{c}</span>)}
      </Box>
      <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap", mb: 2 }}>
        <Button variant="outlined" size="small" onClick={() => navigator.clipboard?.writeText(codes.join("\n"))}>Copy</Button>
        <Button variant="outlined" size="small" onClick={download}>Download .txt</Button>
      </Box>
      <FormControlLabel
        control={<Checkbox checked={saved} onChange={(e) => setSaved(e.target.checked)} />}
        label={<Typography sx={{ fontSize: "0.85rem" }}>I've saved these codes</Typography>}
      />
      <Box sx={{ mt: 1 }}>
        <Button variant="contained" disabled={!saved} onClick={onDone} sx={{ textTransform: "none" }}>{doneLabel}</Button>
      </Box>
    </Box>
  );
}

export default function SecuritySettings() {
  const router = useRouter();
  const { currentUser, mfaSetupRequired, applySession } = useApp();
  const [status, setStatus] = useState(null);
  const [setup, setSetup] = useState(null); // { secret, otpauth_uri, qr }
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState(null);
  const [pendingSession, setPendingSession] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [disablePw, setDisablePw] = useState("");
  const [showDisable, setShowDisable] = useState(false);

  const load = () => api.auth.mfa.status().then(setStatus).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);

  const act = async (fn) => {
    setBusy(true); setError(""); setNotice("");
    try { await fn(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  const startSetup = () => act(async () => {
    const res = await api.auth.mfa.setup();
    const qr = await QRCode.toDataURL(res.otpauth_uri, { margin: 1, width: 200 });
    setSetup({ ...res, qr });
    setCode("");
  });

  const enable = (e) => {
    e.preventDefault();
    act(async () => {
      const res = await api.auth.mfa.enable(code);
      setCodes(res.recovery_codes);
      setPendingSession(res);
      setSetup(null);
      setCode("");
    });
  };

  const finishEnrolment = () => {
    const wasRequired = mfaSetupRequired;
    if (pendingSession) applySession(pendingSession);
    setCodes(null);
    setPendingSession(null);
    load();
    if (wasRequired) router.replace("/dashboard");
    else setNotice("Two-step verification is on.");
  };

  const newCodes = (e) => {
    e.preventDefault();
    act(async () => {
      const res = await api.auth.mfa.recoveryCodes(code);
      setCodes(res.recovery_codes);
      setCode("");
    });
  };

  const disable = (e) => {
    e.preventDefault();
    act(async () => {
      await api.auth.mfa.disable(disablePw, code);
      setDisablePw(""); setCode(""); setShowDisable(false);
      setNotice("Two-step verification is off.");
      load();
    });
  };

  const secretGroups = setup?.secret.match(/.{1,4}/g)?.join(" ");

  return (
    <Layout title="Security">
      <Box sx={card}>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, mb: 1 }}>
          <ShieldIcon sx={{ color: "var(--accent-gold)" }} />
          <Typography sx={{ fontWeight: 600, fontSize: "1rem" }}>Two-step verification</Typography>
        </Box>
        <Typography sx={{ ...muted, mb: 2 }}>
          After your password, LexPro asks for a code from an authenticator app on your phone, so a
          stolen password alone can't open your firm's client files.
        </Typography>

        {mfaSetupRequired && !codes && (
          <Alert severity="warning" sx={{ mb: 2, fontSize: "0.8rem" }}>
            As {currentUser?.role === "Admin" ? "an" : "a"} {currentUser?.role}, you need to turn this on before you can use LexPro.
          </Alert>
        )}
        {router.query.low_codes === "1" && status?.enabled && !codes && (
          <Alert severity="warning" sx={{ mb: 2, fontSize: "0.8rem" }}>
            You have {status.recovery_codes_remaining} recovery code(s) left. Make new ones below.
          </Alert>
        )}
        {error && <Alert severity="error" sx={{ mb: 2, fontSize: "0.8rem" }}>{error}</Alert>}
        {notice && <Alert severity="success" sx={{ mb: 2, fontSize: "0.8rem" }}>{notice}</Alert>}

        {!status && !error && <CircularProgress size={20} />}

        {codes && (
          <RecoveryCodes codes={codes} onDone={finishEnrolment}
            doneLabel={mfaSetupRequired ? "Continue to LexPro →" : "Done"} />
        )}

        {/* Not enrolled */}
        {status && !status.enabled && !codes && !setup && (
          <Box>
            <Typography sx={{ fontSize: "0.85rem", mb: 2 }}>
              You'll need an authenticator app such as Google Authenticator, Microsoft
              Authenticator or Authy on your phone.
            </Typography>
            <Button variant="contained" onClick={startSetup} disabled={busy} sx={{ textTransform: "none" }}>
              {busy ? <CircularProgress size={18} /> : "Set up two-step verification"}
            </Button>
          </Box>
        )}

        {setup && !codes && (
          <form onSubmit={enable}>
            <Typography sx={{ fontWeight: 600, fontSize: "0.9rem", mb: 1 }}>1. Scan this code with your app</Typography>
            <Box sx={{ display: "flex", gap: 2.5, flexWrap: "wrap", alignItems: "center", mb: 2.5 }}>
              <Box component="img" src={setup.qr} alt="QR code for your authenticator app"
                sx={{ width: 168, height: 168, borderRadius: "8px", background: "#fff", p: 0.5 }} />
              <Box sx={{ minWidth: 0, flex: "1 1 220px" }}>
                <Typography sx={muted}>Can't scan? Enter this key in the app instead:</Typography>
                <Typography sx={{ fontFamily: "monospace", fontSize: "0.9rem", wordBreak: "break-all", mt: 0.5 }}>
                  {secretGroups}
                </Typography>
              </Box>
            </Box>
            <Typography sx={{ fontWeight: 600, fontSize: "0.9rem", mb: 1 }}>2. Enter the code the app shows</Typography>
            <Box sx={{ display: "flex", gap: 1.5, flexWrap: "wrap", alignItems: "center" }}>
              <CodeField value={code} onChange={setCode} autoFocus />
              <Button type="submit" variant="contained" disabled={busy || code.length !== 6} sx={{ textTransform: "none" }}>
                {busy ? <CircularProgress size={18} /> : "Turn on"}
              </Button>
              <Button onClick={() => setSetup(null)} sx={{ textTransform: "none", color: "var(--text-muted)" }}>Cancel</Button>
            </Box>
          </form>
        )}

        {/* Enrolled */}
        {status?.enabled && !codes && (
          <Box>
            <Typography sx={{ fontSize: "0.85rem", mb: 0.5 }}>
              <b>On</b>{status.enabled_at ? ` since ${new Date(status.enabled_at + "Z").toLocaleDateString()}` : ""}.
            </Typography>
            <Typography sx={{ ...muted, mb: 2.5 }}>
              {status.recovery_codes_remaining} of 10 recovery codes left.
            </Typography>

            <form onSubmit={newCodes}>
              <Typography sx={{ fontWeight: 600, fontSize: "0.85rem", mb: 1 }}>Make new recovery codes</Typography>
              <Typography sx={{ ...muted, mb: 1.5 }}>Your old codes stop working. Enter a code from your app to confirm.</Typography>
              <Box sx={{ display: "flex", gap: 1.5, flexWrap: "wrap", mb: 3 }}>
                <CodeField value={showDisable ? "" : code} onChange={setCode} disabled={showDisable} />
                <Button type="submit" variant="outlined" disabled={busy || showDisable || code.length !== 6} sx={{ textTransform: "none" }}>
                  New codes
                </Button>
              </Box>
            </form>

            {!status.required && !showDisable && (
              <Button color="error" size="small" onClick={() => { setShowDisable(true); setCode(""); }} sx={{ textTransform: "none" }}>
                Turn off two-step verification
              </Button>
            )}
            {status.required && (
              <Typography sx={muted}>Your role requires two-step verification, so it can't be turned off.</Typography>
            )}
            {showDisable && (
              <form onSubmit={disable}>
                <Typography sx={{ fontWeight: 600, fontSize: "0.85rem", mb: 1.5 }}>Turn off two-step verification</Typography>
                <Box sx={{ display: "flex", gap: 1.5, flexWrap: "wrap", alignItems: "center" }}>
                  <TextField label="Password" type="password" size="small" required value={disablePw}
                    autoComplete="current-password" onChange={(e) => setDisablePw(e.target.value)}
                    sx={{ width: { xs: "100%", sm: 200 } }} />
                  <CodeField value={code} onChange={setCode} />
                  <Button type="submit" color="error" variant="contained" disabled={busy} sx={{ textTransform: "none" }}>Turn off</Button>
                  <Button onClick={() => setShowDisable(false)} sx={{ textTransform: "none" }}>Cancel</Button>
                </Box>
              </form>
            )}
          </Box>
        )}
      </Box>
    </Layout>
  );
}
