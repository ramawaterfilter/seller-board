import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MyAccess } from '.';

afterEach(cleanup);
const identity = { id: 'u1', email: 'owner@example.test', display_name: 'SYNTH Owner', workspace_ids: ['ws'],
  csrf_token: 'c', authentication_method: 'mfa' as const };
const grants = [{ function_code: 'profit.read', product_scope: '*', market_scope: 'IN' }];

describe('REQ-006 my access', () => {
  it('shows the session and scopes and navigates to settings', async () => {
    const onNavigate = vi.fn();
    const { container } = render(<MyAccess identity={identity} workspace="ws" grants={grants} preview={false}
      canManageUsers onNavigate={onNavigate} />);
    expect(screen.getByText('SYNTH Owner')).toBeDefined();
    expect(screen.getByText('Password + multi-factor verification')).toBeDefined();
    expect(screen.getByRole('rowheader', { name: 'profit.read' }).closest('tr')!.textContent).toContain('IN');
    fireEvent.click(screen.getByRole('button', { name: 'Manage users and roles' }));
    expect(onNavigate).toHaveBeenCalledWith('/settings/users');
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });

  it('shows the preview state without actions', () => {
    render(<MyAccess identity={null} workspace="" grants={[]} preview canManageUsers={false} onNavigate={() => undefined} />);
    expect(screen.getByText('Preview only')).toBeDefined();
    expect(screen.queryByRole('button')).toBeNull();
  });
});
