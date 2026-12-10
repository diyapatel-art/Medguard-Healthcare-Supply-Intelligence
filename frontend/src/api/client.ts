const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '');
const TOKEN_KEY = 'medguard_access_token';
const USER_KEY = 'medguard_user_profile';

export class ApiClientError extends Error {
  status: number;
  issueType?: string;

  constructor(message: string, status: number, issueType?: string) {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.issueType = issueType;
  }
}

type UnauthorizedHandler = () => void;
let onUnauthorized: UnauthorizedHandler | null = null;

export function registerUnauthorizedHandler(handler: UnauthorizedHandler) {
  onUnauthorized = handler;
}

export function getStoredToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setStoredSession(token: string, userJson: string) {
  sessionStorage.setItem(TOKEN_KEY, token);
  sessionStorage.setItem(USER_KEY, userJson);
}

export function getStoredUserJson(): string | null {
  return sessionStorage.getItem(USER_KEY);
}

export function clearStoredSession() {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(USER_KEY);
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  { skipAuthRedirect = false }: { skipAuthRedirect?: boolean } = {},
): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers);
  if (!headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }

  if (!response.ok) {
    if (response.status === 401 && !skipAuthRedirect && onUnauthorized) {
      onUnauthorized();
    }
    let message = `Request failed (${response.status})`;
    let issueType: string | undefined;
    if (parsed && typeof parsed === 'object' && 'detail' in parsed) {
      const detail = (parsed as { detail: unknown }).detail;
      if (typeof detail === 'string') {
        message = detail;
      } else if (detail && typeof detail === 'object') {
        const obj = detail as { message?: string; issue_type?: string };
        message = obj.message || JSON.stringify(detail);
        issueType = obj.issue_type;
      } else if (Array.isArray(detail)) {
        message = detail.map((d: { msg?: string }) => d.msg || 'Validation error').join('; ');
      }
    }
    throw new ApiClientError(message, response.status, issueType);
  }

  return parsed as T;
}
