import { createContext, useContext, useState, useEffect, useCallback, useRef } from "react";
import { useRouter } from "next/router";
import api from "../lib/api";

const LEGACY_KEYS = ["lexpro_token", "lexpro_user", "lexpro_tenant"];
const EMPTY_DATA = { clients: [], cases: [], invoices: [], documents: [], events: [], timeEntries: [], staff: [] };

const AppContext = createContext(null);

export function AppProvider({ children }) {
  const router = useRouter();
  const [mfaSetupRequired, setMfaSetupRequired] = useState(false);
  const authRef = useRef(false);
  const [currentTenant, setCurrentTenant] = useState(null);
  const [currentUser, setCurrentUser] = useState(null);
  const [tenants, setTenants] = useState([]);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [loading, setLoading] = useState(true);
  const [tenantData, setTenantData] = useState(EMPTY_DATA);
  const [stats, setStats] = useState({
    activeCases: 0, totalClients: 0, totalStaff: 0,
    pendingInvoices: 0, overdueInvoices: 0, totalRevenue: 0,
    totalBilled: 0, unbilledHours: 0, upcomingHearings: 0, collectionRate: 0,
  });

  const applySession = useCallback((res) => {
    setCurrentUser(res.user);
    setCurrentTenant(res.tenant);
    setMfaSetupRequired(Boolean(res.mfa_setup_required));
    setIsAuthenticated(true);
    authRef.current = true;
  }, []);

  const clearSession = useCallback(() => {
    authRef.current = false;
    setCurrentUser(null);
    setCurrentTenant(null);
    setMfaSetupRequired(false);
    setIsAuthenticated(false);
    setTenantData(EMPTY_DATA);
  }, []);

  // Restore the session from the httpOnly cookie (the API refreshes it if needed).
  useEffect(() => {
    try { LEGACY_KEYS.forEach((k) => localStorage.removeItem(k)); } catch (_) {}
    api.auth.session()
      .then(applySession)
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [applySession]);

  useEffect(() => {
    const onExpired = () => {
      if (!authRef.current) return; // anonymous visitors aren't redirected
      clearSession();
      router.replace("/login?expired=1");
    };
    const onSetup = () => setMfaSetupRequired(true);
    window.addEventListener("lexpro:session-expired", onExpired);
    window.addEventListener("lexpro:mfa-setup-required", onSetup);
    return () => {
      window.removeEventListener("lexpro:session-expired", onExpired);
      window.removeEventListener("lexpro:mfa-setup-required", onSetup);
    };
  }, [clearSession, router]);

  useEffect(() => {
    if (!isAuthenticated || mfaSetupRequired) return;
    refreshAll();
  }, [isAuthenticated, mfaSetupRequired]);

  const refreshAll = useCallback(async () => {
    try {
      const [statsData, clients, cases, invoices, documents, events, staff, timeEntries] = await Promise.all([
        api.dashboard.stats(),
        api.clients.list(),
        api.cases.list(),
        api.billing.list(),
        api.documents.list(),
        api.calendar.list(),
        api.staff.list(),
        api.time.list(),
      ]);
      setStats({
        activeCases: statsData.active_cases,
        totalClients: statsData.total_clients,
        totalStaff: statsData.total_staff,
        pendingInvoices: statsData.pending_invoices,
        overdueInvoices: statsData.overdue_invoices,
        totalRevenue: statsData.total_revenue,
        totalBilled: statsData.total_billed,
        unbilledHours: statsData.unbilled_hours,
        upcomingHearings: statsData.upcoming_hearings,
        collectionRate: statsData.collection_rate,
      });
      setTenantData({ clients, cases, invoices, documents, events, timeEntries, staff });
    } catch (err) {
      console.error("Failed to load data:", err);
    }
  }, []);

  // Returns the API's answer: status "ok" (signed in), "select_firm" or "mfa_required".
  const login = async (email, password, tenantId) => {
    const res = await api.auth.login(email, password, tenantId);
    if (res.status === "ok") applySession(res);
    return res;
  };

  const verifyMfa = async (code) => {
    const res = await api.auth.verifyMfa(code);
    applySession(res);
    return res;
  };

  const logout = async () => {
    try { await api.auth.logout(); } catch (_) {}
    clearSession();
    router.replace("/login");
  };

  return (
    <AppContext.Provider value={{
      currentTenant, currentUser, tenants, isAuthenticated, loading,
      tenantData, stats, login, verifyMfa, logout, refreshAll,
      applySession, mfaSetupRequired, setMfaSetupRequired,
    }}>
      {children}
    </AppContext.Provider>
  );
}

export const useApp = () => useContext(AppContext);
