"use client";

import React, { useState } from "react";
import {
  ShieldCheck,
  KeyRound,
  CheckCircle2,
  Mail,
  Copy,
  Check,
  AlertCircle,
  Loader2,
} from "lucide-react";
import { User, Organization } from "@/types";
import { api } from "@/lib/api";

interface IndividualIdentityViewProps {
  user: User;
  organizations: Organization[];
  copiedId: string | null;
  onCopy: (text: string, id: string) => void;
  onResendVerification: () => void;
}

export function IndividualIdentityView({
  user,
  organizations,
  copiedId,
  onCopy,
  onResendVerification,
}: IndividualIdentityViewProps) {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [pwdLoading, setPwdLoading] = useState(false);
  const [pwdError, setPwdError] = useState("");
  const [pwdSuccess, setPwdSuccess] = useState("");
  const [resetEmailLoading, setResetEmailLoading] = useState(false);
  const [resetEmailStatus, setResetEmailStatus] = useState("");

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setPwdError("");
    setPwdSuccess("");

    if (newPassword.length < 8) {
      setPwdError("New password must be at least 8 characters long.");
      return;
    }

    if (newPassword !== confirmPassword) {
      setPwdError("New password and confirmation do not match.");
      return;
    }

    setPwdLoading(true);
    try {
      const res = await api.post("/auth/change-password", {
        current_password: currentPassword,
        new_password: newPassword,
      });
      setPwdSuccess(res.data?.message || "Password updated successfully.");
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
    } catch (err: any) {
      setPwdError(
        err.response?.data?.detail || "Failed to update password."
      );
    } finally {
      setPwdLoading(false);
    }
  };

  const handleSendResetEmail = async () => {
    setResetEmailLoading(true);
    setResetEmailStatus("");
    try {
      await api.post("/auth/forgot-password", { email: user.email });
      setResetEmailStatus(`Password reset link dispatched to ${user.email}.`);
    } catch (err: any) {
      setResetEmailStatus(
        err.response?.data?.detail || "Failed to send password reset email."
      );
    } finally {
      setResetEmailLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-800">
        <div>
          <h2 className="text-xl font-bold text-white flex items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-indigo-400" />
            <span>Global Individual Identity Profile</span>
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Root identity subject recognized across the entire Vexxero federated platform.
          </p>
        </div>
      </div>

      {/* Identity Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 shadow-sm">
          <p className="text-xs text-slate-400 mb-1">Subject Identifier (UUID)</p>
          <div className="flex items-center justify-between font-mono text-xs text-indigo-300 break-all bg-slate-950 p-2.5 rounded-xl border border-slate-800">
            <span>{user.id}</span>
            <button
              type="button"
              onClick={() => onCopy(user.id, "user-id")}
              className="text-slate-400 hover:text-white ml-2 shrink-0"
            >
              {copiedId === "user-id" ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
            </button>
          </div>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 shadow-sm">
          <p className="text-xs text-slate-400 mb-1">Account Global Status</p>
          <div className="mt-2">
            <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 mr-1.5"></span>
              {user.status}
            </span>
          </div>
          <p className="text-[11px] text-slate-500 mt-2">Active subject allowed to participate in workspace organizations.</p>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 shadow-sm">
          <p className="text-xs text-slate-400 mb-1">Primary Email Verification</p>
          <div className="mt-2 flex items-center justify-between">
            {user.email_verified ? (
              <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                <CheckCircle2 className="w-3.5 h-3.5 mr-1" />
                Verified
              </span>
            ) : (
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-500/10 text-amber-400 border border-amber-500/20">
                  Unverified
                </span>
                <button
                  onClick={onResendVerification}
                  className="text-xs text-indigo-400 hover:text-indigo-300 underline font-semibold"
                >
                  Resend Email
                </button>
              </div>
            )}
          </div>
          <p className="text-[11px] text-slate-500 mt-2 truncate">{user.email}</p>
        </div>
      </div>

      {/* Password & Credentials Management */}
      <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-sm">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
          <div>
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <KeyRound className="w-4 h-4 text-indigo-400" />
              <span>Password &amp; Credentials</span>
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Update your global VEX IAM password or send a single-use reset link to your verified email.
            </p>
          </div>
          <button
            type="button"
            onClick={handleSendResetEmail}
            disabled={resetEmailLoading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 disabled:opacity-50 transition shrink-0"
          >
            {resetEmailLoading ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Mail className="w-3.5 h-3.5 text-indigo-400" />
            )}
            <span>{resetEmailLoading ? "Sending..." : "Email Reset Link"}</span>
          </button>
        </div>

        {resetEmailStatus && (
          <div className="mb-4 p-3 bg-indigo-500/10 border border-indigo-500/20 rounded-xl flex items-center text-xs text-indigo-300">
            <CheckCircle2 className="w-4 h-4 mr-2 shrink-0 text-indigo-400" />
            <span>{resetEmailStatus}</span>
          </div>
        )}

        {pwdError && (
          <div className="mb-4 p-3 bg-rose-500/10 border border-rose-500/20 rounded-xl flex items-center text-xs text-rose-400">
            <AlertCircle className="w-4 h-4 mr-2 shrink-0" />
            <span>{pwdError}</span>
          </div>
        )}

        {pwdSuccess && (
          <div className="mb-4 p-3 bg-emerald-500/10 border border-emerald-500/20 rounded-xl flex items-center text-xs text-emerald-400">
            <CheckCircle2 className="w-4 h-4 mr-2 shrink-0" />
            <span>{pwdSuccess}</span>
          </div>
        )}

        <form onSubmit={handleChangePassword} className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1">
              Current Password
            </label>
            <input
              type="password"
              required
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500"
              placeholder="Enter current password"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1">
              New Password
            </label>
            <input
              type="password"
              required
              minLength={8}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500"
              placeholder="Minimum 8 characters"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-400 mb-1">
              Confirm New Password
            </label>
            <input
              type="password"
              required
              minLength={8}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500"
              placeholder="Re-enter new password"
            />
          </div>
          <div className="md:col-span-3 flex justify-end">
            <button
              type="submit"
              disabled={pwdLoading}
              className="bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-semibold px-4 py-2 rounded-xl transition flex items-center gap-2 shadow-sm shadow-indigo-600/30"
            >
              {pwdLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{pwdLoading ? "Updating..." : "Update Password"}</span>
            </button>
          </div>
        </form>
      </div>

      {/* Organization Memberships */}
      <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-sm">
        <h3 className="text-sm font-bold text-white mb-1">Workspace Organization Memberships</h3>
        <p className="text-xs text-slate-400 mb-4">
          Business entities where your personal identity has established workspace authorization.
        </p>

        {organizations.length === 0 ? (
          <p className="text-xs text-slate-500 italic">No organization memberships established.</p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {organizations.map((org) => (
              <div
                key={org.id}
                className="p-4 bg-slate-950 border border-slate-800 rounded-xl flex items-center justify-between"
              >
                <div>
                  <h4 className="font-bold text-sm text-white">{org.name}</h4>
                  <p className="text-xs text-slate-400 font-mono">
                    {org.registration_number ? `Reg: ${org.registration_number}` : org.id}
                  </p>
                </div>
                <span className="text-xs bg-indigo-500/10 text-indigo-400 border border-indigo-500/20 px-2.5 py-1 rounded-full font-semibold">
                  {org.status}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
