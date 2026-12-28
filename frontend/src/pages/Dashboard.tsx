import React, { useState } from 'react'
import {
  AlertTriangle,
  BatteryCharging,
  Cpu,
  Lock,
  MapPin,
  RefreshCw,
  Shield,
  Thermometer,
  Unlock,
  Wind,
  Zap,
} from 'lucide-react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../api/client'
import { RouteMapLibre } from '../components/RouteMapLibre'
import { StatusBadge } from '../components/StatusBadge'
import { VehicleExteriorCard } from '../components/VehicleExterior'
import { VehicleStatusResponse, VehicleExterior } from '../types'

interface Props {
  data: VehicleStatusResponse | null
  onRefresh: () => Promise<void>
  onGoSettings: () => void
}

export const Dashboard: React.FC<Props> = ({ data, onRefresh, onGoSettings }) => {
  const [polling, setPolling] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [exterior, setExterior] = useState<VehicleExterior | null>(null)
  const [powerCurve, setPowerCurve] = useState<any[]>([])

  React.useEffect(() => {
    api.getExterior().then(setExterior).catch(() => setExterior(null))
    api.getRecentPower(10).then((res) => setPowerCurve(res.points || [])).catch(() => setPowerCurve([]))
  }, [])

  const handlePoll = async () => {
    setPolling(true)
    setMsg(null)
    try {
      const res = await api.triggerPoll()
      if (!res.ok) setMsg(res.error || '采集失败')
      await onRefresh()
    } catch (e: any) {
      setMsg(e.message)
    } finally {
      setPolling(false)
    }
  }

  const handleSim = async (mode: string) => {
    setPolling(true)
    try {
      await api.simAction(mode)
      await onRefresh()
    } finally {
      setPolling(false)
    }
  }

  const snap = data?.snapshot
  const soc = snap?.soc ?? 0
  const ringRadius = 54
  const ringCircumference = 2 * Math.PI * ringRadius
  const ringOffset = ringCircumference * (1 - Math.min(100, Math.max(0, soc)) / 100)

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-2xl font-bold tracking-tight text-white">
              {data?.vehicle_name || '我的蔚来'}
            </h1>
            <StatusBadge state={snap?.state} />
            <span className="text-xs px-2 py-0.5 rounded-md bg-slate-800 text-slate-300 border border-slate-700">
              数据源: {data?.active_adapter === 'nio_app' ? '蔚来 App' : data?.active_adapter}
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1 flex items-center gap-3 flex-wrap">
            <span>最近同步：{data?.last_poll_at || snap?.timestamp || '尚未同步'}</span>
            {snap?.fota_version && (
              <span className="inline-flex items-center gap-1 text-slate-300">
                <Cpu className="w-3.5 h-3.5 text-[#00A6B2]" />
                {snap.fota_version}
              </span>
            )}
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={handlePoll}
            disabled={polling}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#00A6B2] text-black font-semibold text-sm hover:brightness-95 disabled:opacity-60 transition"
          >
            <RefreshCw className={`w-4 h-4 ${polling ? 'animate-spin' : ''}`} />
            {polling ? '采集中...' : '立即刷新车况'}
          </button>
        </div>
      </div>

      <div className="flex flex-col lg:flex-row gap-8 items-center">
        <div className="flex-1 min-w-0">
          <VehicleExteriorCard data={exterior} />
        </div>
        <div className="lg:w-56 shrink-0 space-y-4">
          {exterior && (
            <div className="text-base font-bold text-white">{exterior.generation_name}</div>
          )}
          <div>
            <div className="text-xs text-slate-400">已记录里程</div>
            <div className="text-2xl font-bold text-white mt-1">
              {data?.summary.total_trip_km ?? 0} <span className="text-xs font-normal text-slate-400">km</span>
            </div>
          </div>
          <div>
            <div className="text-xs text-slate-400">平均百公里电耗</div>
            <div className="text-2xl font-bold text-[#00A6B2] mt-1">
              {data?.summary.avg_consumption || '--'}{' '}
              <span className="text-xs font-normal text-slate-400">kWh/100km</span>
            </div>
          </div>
          <div>
            <div className="text-xs text-slate-400">陪伴天数</div>
            <div className="text-2xl font-bold text-emerald-400 mt-1">
              {data?.basic_stats?.days ?? '--'} <span className="text-xs font-normal text-slate-400">天</span>
            </div>
          </div>
        </div>
      </div>

      {/* Error / Setup Alert */}
      {(data?.last_error || msg || !snap) && (
        <div className="card-glass border-amber-500/40 bg-amber-500/10 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5 text-amber-200 text-sm">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5 text-amber-400" />
            <div>
              <div className="font-semibold">
                {!snap ? '尚未采集到车辆快照' : '采集状态提示'}
              </div>
              <div className="text-xs text-amber-200/80 mt-0.5">
                {msg || data?.last_error || '请前往「系统设置」配置蔚来抓包 URL 和 Bearer Token，或切换为模拟器体验。'}
              </div>
            </div>
          </div>
          <button
            onClick={onGoSettings}
            className="px-3.5 py-1.5 rounded-lg bg-amber-400 text-black text-xs font-semibold shrink-0 hover:bg-amber-300"
          >
            去配置数据源
          </button>
        </div>
      )}

      {/* Simulator Bar */}
      {data?.active_adapter === 'simulator' && (
        <div className="card-glass p-3 flex flex-wrap items-center gap-2 text-xs">
          <span className="text-slate-400 font-medium mr-1">演示控制条：</span>
          <button onClick={() => handleSim('driving')} className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-[#00A6B2]">
            模拟出发
          </button>
          <button onClick={() => handleSim('charging')} className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-sky-300">
            模拟快充
          </button>
          <button onClick={() => handleSim('swapping')} className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-emerald-300">
            模拟换电
          </button>
          <button onClick={() => handleSim('parked')} className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200">
            模拟驻车
          </button>
          <button onClick={() => handleSim('seed_demo')} className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-amber-300 ml-auto">
            生成 6 天演示行程
          </button>
        </div>
      )}

      {/* Primary 3-Column Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Battery & Dual Range */}
        <div className="card-glass p-5 flex flex-col justify-between">
          <div className="flex items-center justify-between mb-3">
            <span className="text-sm font-medium text-slate-300 flex items-center gap-1.5">
              <BatteryCharging className="w-4 h-4 text-[#00A6B2]" />
              电量与双续航
            </span>
            <span className="text-xs text-slate-400 flex items-center gap-1.5">
              {data?.battery_capacity_nominal_kwh ?? 100} kWh {data?.battery_chemistry_label ?? '三元锂'}
              {data?.battery_capacity_measured_kwh && (
                <span
                  className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300 text-[10px]"
                  title={`官方行程实测的电池可用容量 ${data.battery_capacity_measured_kwh} kWh（标称 ${data.battery_capacity_nominal_kwh} kWh，SOC 窗口只覆盖约 ${Math.round((data.battery_capacity_measured_kwh / (data.battery_capacity_nominal_kwh || 1)) * 100)}%）`}
                >
                  实测 {data.battery_capacity_measured_kwh} kWh
                </span>
              )}
            </span>
          </div>

          <div className="flex items-center gap-5 my-2">
            <div className="relative w-32 h-32 shrink-0">
              <svg className="w-full h-full -rotate-90" viewBox="0 0 128 128">
                <circle cx="64" cy="64" r={ringRadius} stroke="#1F2937" strokeWidth="10" fill="none" />
                <circle
                  cx="64"
                  cy="64"
                  r={ringRadius}
                  stroke={soc <= 20 ? '#F43F5E' : '#00A6B2'}
                  strokeWidth="10"
                  strokeLinecap="round"
                  fill="none"
                  strokeDasharray={ringCircumference}
                  strokeDashoffset={ringOffset}
                  className="transition-all duration-700"
                />
              </svg>
              <div className="absolute inset-0 flex flex-col items-center justify-center">
                <span className="text-2xl font-bold text-white">{soc.toFixed(1)}%</span>
                <span className="text-[11px] text-slate-400">SOC</span>
              </div>
            </div>

            <div className="space-y-3 flex-1">
              <div>
                <div className="text-xs text-slate-400">CLTC 表显续航</div>
                <div className="text-2xl font-bold text-white">
                  {snap ? Math.round(snap.est_range_km) : '--'} <span className="text-xs font-normal text-slate-400">km</span>
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-400">动态实际预估</div>
                <div className="text-xl font-semibold text-[#00A6B2]">
                  {snap?.actual_range_km != null ? Math.round(snap.actual_range_km) : '--'}{' '}
                  <span className="text-xs font-normal text-slate-400">km</span>
                </div>
              </div>
            </div>
          </div>

          <div className="pt-3 border-t border-slate-800/80">
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs text-slate-400">最近 10km 功耗曲线</span>
              <Zap className="w-3.5 h-3.5 text-sky-400" />
            </div>
            {powerCurve.length > 1 ? (
              <div className="h-32">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={powerCurve} margin={{ top: 5, right: 5, bottom: 5, left: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1F2937" />
                    <XAxis
                      dataKey="distance_km"
                      stroke="#64748B"
                      fontSize={10}
                      tickFormatter={(v: number) => `${v.toFixed(0)}km`}
                      height={30}
                      domain={[0, 10]}
                      minTickGap={30}
                    />
                    <YAxis
                      stroke="#64748B"
                      fontSize={10}
                      domain={[0, 'auto']}
                      width={20}
                      tickFormatter={(v: number) => `${v.toFixed(0)}`}
                    />
                    <Tooltip
                      contentStyle={{ backgroundColor: '#0E1217', borderColor: '#334155', fontSize: 11 }}
                      formatter={(v: any) => [`${Number(v).toFixed(1)} kW`, '功率']}
                      labelFormatter={(l: any) => `${Number(l).toFixed(1)} km`}
                      cursor={{ stroke: '#00A6B2', strokeWidth: 1 }}
                    />
                    <Area
                      type="monotone"
                      dataKey="power_kw"
                      name="功率"
                      stroke="#00A6B2"
                      fill="#00A6B2"
                      fillOpacity={0.18}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <div className="h-32 flex items-center justify-center text-xs text-slate-500">
                暂无行驶数据
              </div>
            )}
          </div>
        </div>

        {/* Climate, Security & TPMS */}
        <div className="card-glass p-5 flex flex-col justify-between">
          <div className="flex items-center justify-between mb-3">
            <span className="text-sm font-medium text-slate-300 flex items-center gap-1.5">
              <Thermometer className="w-4 h-4 text-sky-400" />
              座舱环境 · 安全 · 四轮胎压
            </span>
            <span className="inline-flex items-center gap-1 text-xs text-slate-300">
              {snap?.locked ? <Lock className="w-3.5 h-3.5 text-emerald-400" /> : <Unlock className="w-3.5 h-3.5 text-rose-400" />}
              {snap?.locked ? '已闭锁' : '未闭锁'}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-2 mb-4">
            <div className="bg-slate-900/70 rounded-xl p-2.5 text-center">
              <div className="text-[11px] text-slate-400">车内温度</div>
              <div className="text-lg font-bold text-white mt-0.5">
                {snap?.inside_temp_c != null ? `${snap.inside_temp_c}°C` : '--'}
              </div>
            </div>
            <div className="bg-slate-900/70 rounded-xl p-2.5 text-center">
              <div className="text-[11px] text-slate-400">车外温度</div>
              <div className="text-lg font-bold text-white mt-0.5">
                {snap?.outside_temp_c != null ? `${snap.outside_temp_c}°C` : '--'}
              </div>
            </div>
            <div className="bg-slate-900/70 rounded-xl p-2.5 text-center">
              <div className="text-[11px] text-slate-400">空调状态</div>
              <div className={`text-sm font-semibold mt-1.5 flex items-center justify-center gap-1 ${snap?.ac_on ? 'text-sky-400' : 'text-slate-400'}`}>
                <Wind className="w-3.5 h-3.5" />
                {snap?.ac_on ? '运行中' : '关闭'}
              </div>
            </div>
          </div>

          {/* 4-Tire Pressure & Temp Grid */}
          <div className="grid grid-cols-2 gap-2.5 mb-3">
            {[
              { name: '左前 FL', bar: snap?.tire_fl, temp: snap?.tire_temp_fl },
              { name: '右前 FR', bar: snap?.tire_fr, temp: snap?.tire_temp_fr },
              { name: '左后 RL', bar: snap?.tire_rl, temp: snap?.tire_temp_rl },
              { name: '右后 RR', bar: snap?.tire_rr, temp: snap?.tire_temp_rr },
            ].map((t) => (
              <div key={t.name} className="bg-slate-900/70 border border-slate-800/80 rounded-xl px-3 py-2 flex items-center justify-between">
                <div>
                  <div className="text-[11px] text-slate-400">{t.name}</div>
                  <div className="text-sm font-bold text-white">{t.bar != null ? `${t.bar} bar` : '--'}</div>
                </div>
                <div className="text-xs text-slate-400">{t.temp != null ? `${t.temp}°C` : ''}</div>
              </div>
            ))}
          </div>

          {/* Mode Pills */}
          <div className="flex flex-wrap gap-1.5 pt-2 border-t border-slate-800/80 text-[11px]">
            <span className={`px-2 py-0.5 rounded-md ${snap?.doors_open ? 'bg-rose-500/20 text-rose-300' : 'bg-slate-800 text-slate-300'}`}>
              车门: {snap?.doors_open ? '未关' : '已关'}
            </span>
            <span className={`px-2 py-0.5 rounded-md ${snap?.windows_open ? 'bg-amber-500/20 text-amber-300' : 'bg-slate-800 text-slate-300'}`}>
              车窗: {snap?.windows_open ? '开启' : '全关'}
            </span>
            <span className={`px-2 py-0.5 rounded-md inline-flex items-center gap-1 ${snap?.defender_mode ? 'bg-[#00A6B2]/20 text-[#00A6B2]' : 'bg-slate-800 text-slate-400'}`}>
              <Shield className="w-3 h-3" />
              守卫: {snap?.defender_mode ? '开启' : '关闭'}
            </span>
            {snap?.pet_mode ? <span className="px-2 py-0.5 rounded-md bg-emerald-500/20 text-emerald-300">宠物模式</span> : null}
            {snap?.camping_mode ? <span className="px-2 py-0.5 rounded-md bg-sky-500/20 text-sky-300">露营模式</span> : null}
          </div>
        </div>

        {/* Live Location Map */}
        <div className="card-glass p-5 flex flex-col">
          <div className="flex items-center justify-between mb-3">
            <span className="text-sm font-medium text-slate-300 flex items-center gap-1.5">
              <MapPin className="w-4 h-4 text-[#00A6B2]" />
              实时位置（高德 GCJ-02）
            </span>
            <span className="text-xs text-slate-400 truncate max-w-[160px]">
              {snap?.address || (snap ? `${snap.latitude.toFixed(4)}, ${snap.longitude.toFixed(4)}` : '--')}
            </span>
          </div>
          <div className="flex-1 min-h-[220px]">
            <RouteMapLibre
              height="230px"
              center={snap ? [snap.latitude, snap.longitude] : undefined}
              points={snap ? [{ latitude: snap.latitude, longitude: snap.longitude, label: snap.address || '我的蔚来' }] : []}
              zoom={14}
            />
          </div>
          {snap && (
            <div className="mt-3 pt-3 border-t border-slate-800/80 text-xs text-slate-400">
              {snap.address || `${snap.latitude.toFixed(6)}, ${snap.longitude.toFixed(6)}`}
            </div>
          )}
        </div>
      </div>

    </div>
  )
}
