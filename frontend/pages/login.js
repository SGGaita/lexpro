import { useState } from "react";
import { useRouter } from "next/router";
import Link from "next/link";
import {
  Box, Typography, Button, TextField, Alert,
  CircularProgress, InputAdornment, IconButton,
} from "@mui/material";
import VisibilityIcon from "@mui/icons-material/Visibility";
import VisibilityOffIcon from "@mui/icons-material/VisibilityOff";
import BalanceIcon from "@mui/icons-material/Balance";
import ArrowBackIcon from "@mui/icons-material/ArrowBack";
import { useApp } from "../context/AppContext";

export default function LoginPage() {
  const router = useRouter();
  const { login, verifyMfa } = useApp();

  const [step, setStep] = useState("password"); // password | firm | mfa
  const [firms, setFirms] = useState([]);
  const [code, setCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const finish = (res) => {
    if (res.recovery_codes_remaining !== undefined && res.recovery_codes_remaining <= 3) {
      router.push("/settings/security?low_codes=1");
    } else {
      router.push(res.mfa_setup_required ? "/settings/security" : "/dashboard");
    }
  };

  const handleAnswer = (res) => {
    if (res.status === "select_firm") { setFirms(res.firms); setStep("firm"); }
    else if (res.status === "mfa_required") { setCode(""); setStep("mfa"); }
    else finish(res);
  };

  const run = async (fn) => {
    setError("");
    setLoading(true);
    try {
      await fn();
    } catch (err) {
      if (err.status === 401 && step === "mfa" && /expired/i.test(err.message)) {
        setStep("password");
        setPassword("");
      }
      setError(err.message || "Something went wrong");
    } finally {
      setLoading(false);
    }
  };

  const handleLogin = (e) => {
    e.preventDefault();
    run(async () => handleAnswer(await login(email, password)));
  };

  const chooseFirm = (tenantId) => run(async () => handleAnswer(await login(email, password, tenantId)));

  const handleCode = (e) => {
    e.preventDefault();
    run(async () => finish(await verifyMfa(code)));
  };

  const backToPassword = () => { setStep("password"); setError(""); setCode(""); };

  const sessionExpired = router.query.expired === "1";

  return (
    <Box sx={{
      minHeight: "100vh",
      background: "var(--bg-base)",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      px: 2,
      position: "relative",
      overflow: "hidden",
    }}>
      {/* Back to home */}
      <Link href="/" passHref>
        <Box sx={{
          position: "absolute", top: 24, left: 24,
          display: "flex", alignItems: "center", gap: 0.5,
          color: "var(--text-muted)", cursor: "pointer",
          fontSize: "0.8rem", fontWeight: 500,
          "&:hover": { color: "var(--text-secondary)" },
          transition: "color 0.15s",
        }}>
          <ArrowBackIcon sx={{ fontSize: 14 }} />
          Back to home
        </Box>
      </Link>

      {/* Ambient glow */}
      <Box sx={{
        position: "absolute",
        width: 500, height: 500, borderRadius: "50%",
        background: "radial-gradient(circle, rgba(212,168,67,0.05) 0%, transparent 70%)",
        top: "50%", left: "50%",
        transform: "translate(-50%,-50%)",
        pointerEvents: "none",
      }} />

      <Box sx={{ width: "100%", maxWidth: 400, position: "relative", zIndex: 1 }}>

        {/* Brand */}
        <Box sx={{ textAlign: "center", mb: 5 }}>
          <Box sx={{ display: "flex", alignItems: "center", justifyContent: "center", gap: 1.5, mb: 1 }}>
            <BalanceIcon sx={{ color: "var(--accent-gold)", fontSize: 26 }} />
            <Typography sx={{
              fontFamily: "'Cormorant Garamond', serif",
              fontSize: "2.4rem", fontWeight: 700,
              color: "var(--accent-gold)", letterSpacing: "-0.02em", lineHeight: 1,
            }}>
              Lex<span style={{ fontStyle: "italic", color: "var(--text-primary)" }}>Pro</span>
            </Typography>
          </Box>
          <Typography sx={{
            fontSize: "0.62rem", color: "var(--text-muted)",
            letterSpacing: "0.2em", textTransform: "uppercase", mt: 0.5,
          }}>
            Legal Management Suite
          </Typography>
          <Box sx={{ width: 32, height: 1, background: "var(--accent-gold)", opacity: 0.4, mx: "auto", mt: 1.5 }} />
        </Box>

        {/* Login card */}
        <Box sx={{
          background: "var(--bg-surface)",
          border: "1px solid var(--border)",
          borderRadius: "16px",
          p: { xs: 3, sm: 4 },
        }}>
          <Typography sx={{
            fontSize: "0.65rem", color: "var(--text-muted)",
            textTransform: "uppercase", letterSpacing: "0.12em",
            mb: 3, textAlign: "center",
          }}>
            {step === "password" && "Sign in to your account"}
            {step === "firm" && "Choose a firm"}
            {step === "mfa" && "Two-step verification"}
          </Typography>

          {sessionExpired && step === "password" && !error && (
            <Alert severity="info" sx={{ mb: 2, fontSize: "0.75rem" }}>
              Your session ended. Please sign in again.
            </Alert>
          )}

          {step === "password" && (
          <form onSubmit={handleLogin}>
            <Box sx={{ display: "flex", flexDirection: "column", gap: 2, mb: 2 }}>
              <TextField
                label="Email Address"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                size="small"
                required
                fullWidth
                autoComplete="email"
                autoFocus
              />
              <TextField
                label="Password"
                type={showPw ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                size="small"
                required
                fullWidth
                autoComplete="current-password"
                InputProps={{
                  endAdornment: (
                    <InputAdornment position="end">
                      <IconButton size="small" onClick={() => setShowPw(!showPw)} tabIndex={-1} aria-label={showPw ? "Hide password" : "Show password"}>
                        {showPw
                          ? <VisibilityOffIcon sx={{ fontSize: 16, color: "var(--text-muted)" }} />
                          : <VisibilityIcon sx={{ fontSize: 16, color: "var(--text-muted)" }} />
                        }
                      </IconButton>
                    </InputAdornment>
                  ),
                }}
              />
            </Box>
            <ErrorBox error={error} />
            <SubmitButton loading={loading} label="Sign In →" />
          </form>
          )}

          {step === "firm" && (
            <Box>
              <Typography sx={{ fontSize: "0.8rem", color: "var(--text-secondary)", mb: 2 }}>
                {email} has an account at more than one firm. Which one do you want to open?
              </Typography>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 1, mb: 2 }}>
                {firms.map((f) => (
                  <Box
                    key={f.id}
                    component="button"
                    type="button"
                    disabled={loading}
                    onClick={() => chooseFirm(f.id)}
                    sx={{
                      display: "flex", alignItems: "center", gap: 1.5, width: "100%",
                      p: 1.5, borderRadius: "10px", cursor: "pointer", textAlign: "left",
                      background: "var(--bg-elevated)", border: "1px solid var(--border)",
                      color: "var(--text-primary)", font: "inherit",
                      "&:hover, &:focus-visible": { borderColor: "var(--accent-gold)", outline: "none" },
                    }}
                  >
                    <Box sx={{
                      width: 32, height: 32, borderRadius: "8px", flexShrink: 0,
                      background: f.color || "#D4A843", color: "#0A0F1A",
                      display: "flex", alignItems: "center", justifyContent: "center",
                      fontSize: "0.65rem", fontWeight: 700,
                    }}>
                      {f.logo || f.name.slice(0, 2).toUpperCase()}
                    </Box>
                    <Box sx={{ minWidth: 0 }}>
                      <Typography sx={{ fontSize: "0.85rem", fontWeight: 600 }}>{f.name}</Typography>
                      {f.location && <Typography sx={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>{f.location}</Typography>}
                    </Box>
                  </Box>
                ))}
              </Box>
              <ErrorBox error={error} />
              <Button fullWidth onClick={backToPassword} sx={{ textTransform: "none", fontSize: "0.8rem" }}>
                ← Use a different account
              </Button>
            </Box>
          )}

          {step === "mfa" && (
            <form onSubmit={handleCode}>
              <Typography sx={{ fontSize: "0.8rem", color: "var(--text-secondary)", mb: 2 }}>
                {useRecovery
                  ? "Enter one of the recovery codes you saved when you set up two-step verification. Each code works once."
                  : "Open your authenticator app and enter the 6-digit code for LexPro."}
              </Typography>
              <TextField
                label={useRecovery ? "Recovery code" : "6-digit code"}
                value={code}
                onChange={(e) => setCode(useRecovery ? e.target.value : e.target.value.replace(/\D/g, "").slice(0, 6))}
                size="small"
                required
                fullWidth
                autoFocus
                autoComplete="one-time-code"
                inputProps={useRecovery ? {} : { inputMode: "numeric", pattern: "[0-9]{6}", maxLength: 6 }}
                sx={{ mb: 2, "& input": { letterSpacing: useRecovery ? "0.05em" : "0.4em", fontSize: "1.1rem" } }}
              />
              <ErrorBox error={error} />
              <SubmitButton loading={loading} label="Verify →" />
              <Box sx={{ display: "flex", justifyContent: "space-between", mt: 1.5 }}>
                <Button size="small" onClick={() => { setUseRecovery(!useRecovery); setCode(""); setError(""); }}
                  sx={{ textTransform: "none", fontSize: "0.75rem" }}>
                  {useRecovery ? "Use authenticator code" : "Use a recovery code"}
                </Button>
                <Button size="small" onClick={backToPassword} sx={{ textTransform: "none", fontSize: "0.75rem", color: "var(--text-muted)" }}>
                  Cancel
                </Button>
              </Box>
              <Typography sx={{ fontSize: "0.7rem", color: "var(--text-muted)", mt: 2 }}>
                Lost your phone and your recovery codes? Ask your firm's admin to reset two-step verification for you.
              </Typography>
            </form>
          )}
        </Box>

        {/* Register link */}
        <Box sx={{ textAlign: "center", mt: 3 }}>
          <Typography sx={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
            New law firm?{" "}
            <Link href="/onboarding" passHref>
              <span style={{ color: "var(--accent-gold)", cursor: "pointer", fontWeight: 600 }}>
                Register your firm →
              </span>
            </Link>
          </Typography>
        </Box>

      </Box>
    </Box>
  );
}

function ErrorBox({ error }) {
  if (!error) return null;
  return (
    <Alert
      severity="error"
      sx={{
        mb: 2, fontSize: "0.75rem",
        background: "rgba(231,76,60,0.08)",
        color: "#E74C3C",
        border: "1px solid rgba(231,76,60,0.2)",
        "& .MuiAlert-icon": { fontSize: 18 },
      }}
    >
      {error}
    </Alert>
  );
}

function SubmitButton({ loading, label }) {
  return (
    <Button
      type="submit"
      variant="contained"
      fullWidth
      disabled={loading}
      sx={{ py: 1.5, fontSize: "0.88rem", fontWeight: 600, borderRadius: "8px", textTransform: "none" }}
    >
      {loading ? <CircularProgress size={18} sx={{ color: "#0A0F1A" }} /> : label}
    </Button>
  );
}
