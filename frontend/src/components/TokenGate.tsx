import React, { useState } from 'react'
import { KeyRound, ShieldCheck } from 'lucide-react'
import { AuthError, setAccessToken } from '../api/client'

interface Props {
  onAuthenticated: () => void
  message?: string
}

/**
 * 访问令牌门禁。
 *
 * NIO Mate 的管理接口全部需要访问令牌（与 Stash 推送用的 X-Sync-Token 同一个）。
 * 令牌在 NAS 上可从 data/access_token.txt 取得，也可用环境变量 NIOMATE_ACCESS_TOKEN 指定。
 */
export const TokenGate: React.FC<Props> = ({ onAuthenticated, message }) => {
  const [token, setToken] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    const value = token.trim()
    if (!value) return
    setBusy(true)
    setError(null)
    setAccessToken(value)
    try {
      const res = await fetch('/api/v1/vehicle/status', { headers: { 'X-Access-Token': value } })
      if (res.status === 401) {
        setAccessToken('')
        throw new AuthError('令牌不正确，请检查 NAS 上的 data/access_token.txt')
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      onAuthenticated()
    } catch (err: any) {
      setError(err?.message || '验证失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="min-h-screen bg-[#0B0E11] text-slate-100 flex items-center justify-center p-5">
      <div className="w-full max-w-md card-glass p-6 space-y-4">
        <div className="flex items-center gap-2.5">
          <img src="/nio-logo.svg" alt="NIO" className="w-9 h-9 object-contain shrink-0" />
          <div className="min-w-0">
            <div className="font-bold text-base text-white">NIO Mate</div>
            <div className="text-xs text-slate-400">蔚来私有化车联网中心</div>
          </div>
        </div>

        <div className="flex items-start gap-2 text-xs text-slate-400 bg-slate-900/60 border border-slate-800 rounded-xl px-3 py-2.5">
          <ShieldCheck className="w-4 h-4 text-[#00A6B2] shrink-0 mt-0.5" />
          <span>管理接口已启用访问令牌保护，所有数据读写都需要令牌。请粘贴令牌后继续。</span>
        </div>

        {message && (
          <div className="text-xs text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded-lg px-3 py-2">
            {message}
          </div>
        )}

        <form onSubmit={submit} className="space-y-3">
          <div>
            <label className="text-xs text-slate-400">访问令牌</label>
            <input
              type="password"
              value={token}
              autoFocus
              onChange={(e) => setToken(e.target.value)}
              placeholder="粘贴访问令牌"
              className="mt-1 w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white font-mono focus:border-[#00A6B2] outline-none"
            />
          </div>
          {error && <div className="text-xs text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-lg px-3 py-2">{error}</div>}
          <button
            type="submit"
            disabled={busy || !token.trim()}
            className="w-full inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-xl bg-[#00A6B2] text-black font-semibold text-sm disabled:opacity-50"
          >
            <KeyRound className="w-4 h-4" />
            {busy ? '验证中...' : '进入'}
          </button>
        </form>

        <p className="text-[11px] text-slate-500 leading-relaxed">
          令牌获取方式：NAS 上打开 <code className="text-slate-400 font-mono">data/access_token.txt</code>，
          或用 <code className="text-slate-400 font-mono">docker logs niomate</code> 查看启动日志；
          也可在 compose 中设置 <code className="text-slate-400 font-mono">NIOMATE_ACCESS_TOKEN</code> 自行指定。
        </p>
      </div>
    </div>
  )
}
