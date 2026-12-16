/* Wire types for /api/v1 auth and session endpoints. */
export interface Identity {
  id: string;
  email: string;
  display_name: string;
  workspace_ids: string[];
  workspaces?: { id: string; name: string; demo_mode: boolean }[];
  csrf_token: string;
  authentication_method?: 'password' | 'mfa';
}
export interface Grant {
  function_code: string;
  product_scope: string;
  market_scope: string;
}
export interface Challenge { challenge_id: string; method: 'totp' | 'email'; expires_in: number }
