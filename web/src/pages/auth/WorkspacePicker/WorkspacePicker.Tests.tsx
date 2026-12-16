import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { WorkspacePicker } from '.';

afterEach(cleanup);
const identity = { id: 'u1', email: 'owner@example.test', display_name: 'SYNTH Owner', csrf_token: 'c',
  workspace_ids: ['ws-1', 'ws-2'], workspaces: [{ id: 'ws-1', name: 'SYNTH Retail', demo_mode: false }] };

describe('workspace chooser', () => {
  it('lists assigned workspaces, picks one and signs out', async () => {
    const onPick = vi.fn(), onLogout = vi.fn();
    const { container } = render(<WorkspacePicker identity={identity} error="" theme={null} onPick={onPick}
      onLogout={onLogout} signingOut={false} />);
    expect(screen.getByRole('heading', { level: 1, name: 'Choose a workspace' })).toBeDefined();
    expect(screen.getByText('YOUR BUSINESS, ORGANIZED')).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: /SYNTH Retail/ }));
    expect(onPick).toHaveBeenCalledWith('ws-1');
    expect(screen.getByRole('button', { name: /Workspace 2/ })).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: /Sign out/ }));
    expect(onLogout).toHaveBeenCalledOnce();
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });

  it('explains an empty assignment and shows errors', () => {
    render(<WorkspacePicker identity={{ ...identity, workspace_ids: [] }} error="Sign out failed." theme={null}
      onPick={() => undefined} onLogout={() => undefined} signingOut />);
    expect(screen.getByText('No workspace assigned')).toBeDefined();
    expect(screen.getByRole('alert').textContent).toContain('Sign out failed.');
    expect((screen.getByRole('button', { name: /Sign out/ }) as HTMLButtonElement).disabled).toBe(true);
  });
});
