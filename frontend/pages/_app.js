import { AppProvider } from "../context/AppContext";
import { createTheme, ThemeProvider } from "@mui/material/styles";
import CssBaseline from "@mui/material/CssBaseline";
import "../styles/globals.css";
import { Box, Button, Typography } from "@mui/material";
import { ErrorBoundary, initMonitoring } from "../lib/monitoring";

initMonitoring();

function Crashed({ resetError }) {
  return (
    <Box sx={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center", p: 3, textAlign: "center" }}>
      <Box sx={{ maxWidth: 420 }}>
        <Typography sx={{ fontWeight: 600, mb: 1 }}>Something went wrong on this screen</Typography>
        <Typography sx={{ fontSize: "0.85rem", color: "var(--text-muted)", mb: 2 }}>
          We've been notified. Your data is safe; try again, or go back to the dashboard.
        </Typography>
        <Button variant="contained" onClick={resetError} sx={{ mr: 1 }}>Try again</Button>
        <Button href="/dashboard">Dashboard</Button>
      </Box>
    </Box>
  );
}

const theme = createTheme({
  palette: { mode: "dark", primary: { main: "#D4A843" }, secondary: { main: "#4A90D9" }, background: { default: "#0A0F1A", paper: "#1E2D42" }, text: { primary: "#E8DCC8", secondary: "#8B9BB4" } },
  typography: { fontFamily: "'DM Sans', sans-serif" },
  components: {
    MuiButton: { styleOverrides: { root: { textTransform: "none", fontWeight: 500, borderRadius: 8 }, contained: { background: "#D4A843", color: "#0A0F1A", "&:hover": { background: "#C09530" } } } },
    MuiChip: { styleOverrides: { root: { borderRadius: 6 } } },
  },
});

export default function App({ Component, pageProps }) {
  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <ErrorBoundary fallback={Crashed}>
        <AppProvider>
          <Component {...pageProps} />
        </AppProvider>
      </ErrorBoundary>
    </ThemeProvider>
  );
}
