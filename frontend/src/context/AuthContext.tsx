import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import {
  ApiClientError,
  clearStoredSession,
  getStoredToken,
  getStoredUserJson,
  registerUnauthorizedHandler,
  setStoredSession,
} from '../api/client';
import { medguardApi } from '../api/medguardApi';
import type { UserProfile } from '../types/api';

interface AuthContextValue {
  user: UserProfile | null;
  token: string | null;
  isLoading: boolean;
  login: (email: string, password: string) => Promise<UserProfile>;
  logout: () => void;
  sessionExpiredMessage: string | null;
  clearSessionMessage: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(() => getStoredToken());
  const [user, setUser] = useState<UserProfile | null>(() => {
    const raw = getStoredUserJson();
    if (!raw) return null;
    try {
      return JSON.parse(raw) as UserProfile;
    } catch {
      return null;
    }
  });
  const [isLoading, setIsLoading] = useState<boolean>(Boolean(getStoredToken()));
  const [sessionExpiredMessage, setSessionExpiredMessage] = useState<string | null>(null);

  const logout = useCallback(() => {
    if (getStoredToken()) {
      medguardApi.logout().catch(() => {
        // Best-effort server-side revocation; always clear local session immediately
      });
    }
    clearStoredSession();
    setToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    registerUnauthorizedHandler(() => {
      clearStoredSession();
      setToken(null);
      setUser(null);
      setSessionExpiredMessage('Your session expired or is no longer valid. Please sign in again.');
    });
  }, []);

  useEffect(() => {
    let active = true;
    const storedToken = getStoredToken();
    if (!storedToken) {
      setIsLoading(false);
      return;
    }
    medguardApi
      .me()
      .then((profile) => {
        if (!active) return;
        setUser(profile);
        setStoredSession(storedToken, JSON.stringify(profile));
      })
      .catch((err) => {
        if (!active) return;
        // Clear session only on explicit 401; preserve token on transient 429/network hiccups
        if (err instanceof ApiClientError && err.status === 401) {
          clearStoredSession();
          setToken(null);
          setUser(null);
        }
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await medguardApi.login(email, password);
    setStoredSession(res.access_token, JSON.stringify(res.user));
    setToken(res.access_token);
    setUser(res.user);
    setSessionExpiredMessage(null);
    return res.user;
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        isLoading,
        login,
        logout,
        sessionExpiredMessage,
        clearSessionMessage: () => setSessionExpiredMessage(null),
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
