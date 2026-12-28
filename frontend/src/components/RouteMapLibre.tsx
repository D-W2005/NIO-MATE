import React, { useEffect, useRef, useState, useCallback } from 'react'
import * as maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { FootprintTrack, VisitedCity } from '../types'
import { gcj02ToWgs84 } from '../utils/geo'

if (!(window as any).__MAPLIBRE_WORKER_SET__) {
  ;(maplibregl as any).config.WORKER_URL = '/maplibre/maplibre-gl-worker.mjs'
  ;(window as any).__MAPLIBRE_WORKER_SET__ = true
}

interface Point {
  latitude: number
  longitude: number
  label?: string
}

interface RouteMapProps {
  center?: [number, number]
  points?: Point[]
  tracks?: FootprintTrack[]
  cityMarkers?: VisitedCity[]
  onSelectTrip?: (tripId: number) => void
  height?: string
  zoom?: number
}

const escapeHtml = (s: string) =>
  s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')

const toWgs84 = (lat: number, lng: number): [number, number] => {
  const [wlat, wlng] = gcj02ToWgs84(lat, lng)
  return [wlng, wlat]
}

type StyleKey = 'light' | 'dark'

export const RouteMapLibre: React.FC<RouteMapProps> = ({
  center,
  points = [],
  tracks,
  cityMarkers = [],
  onSelectTrip,
  height = '280px',
  zoom = 13,
}) => {
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<maplibregl.Map | null>(null)
  const loadingRef = useRef(true)
  const onSelectTripRef = useRef(onSelectTrip)
  const markersRef = useRef<maplibregl.Marker[]>([])
  const popupsRef = useRef<maplibregl.Popup[]>([])
  const hoveredTripIdRef = useRef<number | null>(null)
  const hasAnimatedRef = useRef(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string>('')
  const [styleKey, setStyleKey] = useState<StyleKey>('dark')
  const styleRef = useRef<StyleKey>('dark')
  const [mapReady, setMapReady] = useState(false)

  onSelectTripRef.current = onSelectTrip

  const styleUrl = useCallback(
    (k: StyleKey) => `/styles/apple-${k}.json`,
    []
  )

  // Init map once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return

    loadingRef.current = true
    setLoading(true)
    setError('')

    try {
      const initCenter = center ?? [35.0, 104.0] // 中国中心 [lat, lng]，避免默认上海
      const [clng, clat] = toWgs84(initCenter[0], initCenter[1])
      // Start from a wide view so the first flyTo reads as a push-in
      const initZoom = hasAnimatedRef.current ? zoom : 4
      const map = new maplibregl.Map({
        container: containerRef.current,
        style: styleUrl('dark'),
        center: [clng, clat],
        zoom: initZoom,
        attributionControl: false,
      })

      map.on('load', () => {
        loadingRef.current = false
        setLoading(false)
        setMapReady(true)
      })

      map.on('error', (e: any) => {
        console.error('[RouteMapLibre] Map error:', e)
        setError(`Map error: ${e.error?.message || 'Unknown error'}`)
        loadingRef.current = false
        setLoading(false)
      })

      const timeoutId = setTimeout(() => {
        if (loadingRef.current) {
          console.warn('[RouteMapLibre] Load timeout after 10s')
          setError('Map load timeout - tiles may be blocked')
          loadingRef.current = false
          setLoading(false)
        }
      }, 10000)

      mapRef.current = map

      return () => {
        clearTimeout(timeoutId)
        map.remove()
        mapRef.current = null
        setMapReady(false)
      }
    } catch (err: any) {
      console.error('[RouteMapLibre] Init error:', err)
      setError(`Init failed: ${err.message}`)
      loadingRef.current = false
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Style switch
  useEffect(() => {
    const map = mapRef.current
    if (!map || !mapReady) return
    if (styleRef.current === styleKey) return
    styleRef.current = styleKey
    map.setStyle(styleUrl(styleKey))
    map.once('styledata', () => {
      // Re-render layers after style change
      renderLayers()
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [styleKey, mapReady])

  // Register layer-scoped event listeners once (layer ids are fixed;
  // MapLibre only fires them while the layer exists, so re-registering
  // on every renderLayers call would duplicate handlers).
  useEffect(() => {
    const map = mapRef.current
    if (!map || !mapReady) return

    const onTrackMouseMove = (e: any) => {
      if (e.features && e.features.length > 0) {
        const f = e.features[0]
        const tripId = f.properties?.trip_id as number | null
        if (tripId === null || tripId === undefined) return
        const prev = hoveredTripIdRef.current
        if (prev !== tripId) {
          if (prev !== null && map.getSource('route-tracks-src')) {
            map.setFeatureState(
              { source: 'route-tracks-src', id: prev },
              { hover: false }
            )
          }
          hoveredTripIdRef.current = tripId
          if (map.getSource('route-tracks-src')) {
            map.setFeatureState(
              { source: 'route-tracks-src', id: tripId },
              { hover: true }
            )
          }
        }
        map.getCanvas().style.cursor = 'pointer'
      }
    }
    const onTrackMouseLeave = () => {
      const prev = hoveredTripIdRef.current
      if (prev !== null && map.getSource('route-tracks-src')) {
        map.setFeatureState(
          { source: 'route-tracks-src', id: prev },
          { hover: false }
        )
      }
      hoveredTripIdRef.current = null
      map.getCanvas().style.cursor = ''
    }
    const onTrackClick = (e: any) => {
      if (!e.features || e.features.length === 0) return
      popupsRef.current.forEach((p) => p.remove())
      popupsRef.current = []
      const f = e.features[0]
      const p = f.properties || {}
      const coords = (f.geometry as any).coordinates[0]
      const dateLabel = (p.started_at || '').replace('T', ' ').slice(0, 16)
      const html = `
        <div style="font-size:12px;line-height:1.5;min-width:180px;">
          <div style="font-weight:600;margin-bottom:2px;">${escapeHtml(p.start_address)} → ${escapeHtml(p.end_address)}</div>
          <div style="color:#64748b;margin-bottom:4px;">${escapeHtml(dateLabel)} · ${p.distance_km} km · ${Math.round(p.duration_min)} min</div>
        </div>
      `
      const popup = new maplibregl.Popup({ offset: 15 }).setLngLat(coords).setHTML(html)
      popup.addTo(map)
      popupsRef.current.push(popup)
      if (onSelectTripRef.current) {
        const btn = document.createElement('button')
        btn.textContent = '查看该行程详情'
        btn.style.cssText =
          'background:#0f172a;color:#00A6B2;border:none;border-radius:6px;padding:3px 8px;font-size:11px;font-weight:600;cursor:pointer;margin-top:4px;'
        btn.onclick = () => {
          popup.remove()
          onSelectTripRef.current?.(p.trip_id)
        }
        const popupEl = popup.getElement()
        if (popupEl) popupEl.appendChild(btn)
      }
    }
    const onCityMouseEnter = (e: any) => {
      if (e.features && e.features.length > 0) {
        const p = e.features[0].properties
        map.getCanvas().style.cursor = 'pointer'
        popupsRef.current.forEach((pp) => pp.remove())
        popupsRef.current = []
        const popup = new maplibregl.Popup({ offset: 10 })
          .setLngLat(e.lngLat)
          .setHTML(`${escapeHtml(p.city)}（${p.visit_count} 次）`)
        popup.addTo(map)
        popupsRef.current.push(popup)
      }
    }
    const onCityMouseLeave = () => {
      map.getCanvas().style.cursor = ''
      popupsRef.current.forEach((pp) => pp.remove())
      popupsRef.current = []
    }

    map.on('mousemove', 'route-tracks', onTrackMouseMove)
    map.on('mouseleave', 'route-tracks', onTrackMouseLeave)
    map.on('click', 'route-tracks', onTrackClick)
    map.on('mouseenter', 'route-cities', onCityMouseEnter)
    map.on('mouseleave', 'route-cities', onCityMouseLeave)

    return () => {
      map.off('mousemove', 'route-tracks', onTrackMouseMove)
      map.off('mouseleave', 'route-tracks', onTrackMouseLeave)
      map.off('click', 'route-tracks', onTrackClick)
      map.off('mouseenter', 'route-cities', onCityMouseEnter)
      map.off('mouseleave', 'route-cities', onCityMouseLeave)
    }
  }, [mapReady])

  // Render data layers whenever inputs change
  const renderLayers = useCallback(() => {
    const map = mapRef.current
    if (!map || !mapReady) return

    // Clear old markers and popups
    markersRef.current.forEach((m) => m.remove())
    markersRef.current = []
    popupsRef.current.forEach((p) => p.remove())
    popupsRef.current = []

    // Remove old layers/sources
    const layerIds = ['route-tracks', 'route-points-line', 'route-cities']
    layerIds.forEach((id) => {
      if (map.getLayer(id)) map.removeLayer(id)
    })
    const srcIds = ['route-tracks-src', 'route-points-src', 'route-cities-src']
    srcIds.forEach((id) => {
      if (map.getSource(id)) map.removeSource(id)
    })

    const bounds = new maplibregl.LngLatBounds()
    let hasBounds = false

    if (tracks !== undefined) {
      // Tracks mode
      const total = tracks.length
      const baseOpacity = total > 80 ? 0.45 : total > 20 ? 0.62 : 0.82
      const baseWidth = total > 80 ? 2.5 : 3.2

      const trackFeatures: any[] = []
      tracks.forEach((tr) => {
        if (!tr.points || tr.points.length < 2) return
        const coords = tr.points.map((pt) => toWgs84(pt[0], pt[1]))
        coords.forEach((c) => {
          bounds.extend(c)
          hasBounds = true
        })
        trackFeatures.push({
          type: 'Feature',
          properties: {
            trip_id: tr.trip_id,
            started_at: tr.started_at,
            ended_at: tr.ended_at,
            start_address: tr.start_address || '起点',
            end_address: tr.end_address || '终点',
            distance_km: tr.distance_km,
            duration_min: tr.duration_min,
          },
          geometry: { type: 'LineString', coordinates: coords },
        })
      })

      if (trackFeatures.length > 0) {
        map.addSource('route-tracks-src', {
          type: 'geojson',
          data: { type: 'FeatureCollection', features: trackFeatures },
          promoteId: 'trip_id',
        })
        map.addLayer({
          id: 'route-tracks',
          type: 'line',
          source: 'route-tracks-src',
          layout: { 'line-join': 'round', 'line-cap': 'round' },
          paint: {
            'line-color': [
              'case',
              ['boolean', ['feature-state', 'hover'], false],
              '#38BDF8',
              '#00A6B2',
            ],
            'line-width': [
              'case',
              ['boolean', ['feature-state', 'hover'], false],
              baseWidth + 2,
              baseWidth,
            ],
            'line-opacity': [
              'case',
              ['boolean', ['feature-state', 'hover'], false],
              1,
              baseOpacity,
            ],
          },
        })

      }

      // City markers
      const cityFeatures: any[] = []
      cityMarkers.forEach((cm) => {
        const [wlng, wlat] = toWgs84(cm.lat, cm.lng)
        bounds.extend([wlng, wlat])
        hasBounds = true
        cityFeatures.push({
          type: 'Feature',
          properties: {
            city: cm.city,
            visit_count: cm.visit_count,
          },
          geometry: { type: 'Point', coordinates: [wlng, wlat] },
        })
      })

      if (cityFeatures.length > 0) {
        map.addSource('route-cities-src', {
          type: 'geojson',
          data: { type: 'FeatureCollection', features: cityFeatures },
        })
        map.addLayer({
          id: 'route-cities',
          type: 'circle',
          source: 'route-cities-src',
          paint: {
            'circle-radius': 6,
            'circle-color': '#38BDF8',
            'circle-stroke-color': '#0B0E11',
            'circle-stroke-width': 2,
            'circle-opacity': 0.92,
          },
        })
      }

      if (hasBounds) {
        if (!hasAnimatedRef.current) {
          hasAnimatedRef.current = true
          map.fitBounds(bounds, { padding: 32, maxZoom: 14, duration: 2000 })
        } else {
          map.fitBounds(bounds, { padding: 32, maxZoom: 14 })
        }
      } else if (center) {
        const [clng, clat] = toWgs84(center[0], center[1])
        if (!hasAnimatedRef.current) {
          hasAnimatedRef.current = true
          map.flyTo({ center: [clng, clat], zoom, duration: 1800, essential: true })
        } else {
          map.jumpTo({ center: [clng, clat], zoom })
        }
      }
    } else if (points.length >= 2) {
      // Points polyline mode
      const coords = points.map((p) => toWgs84(p.latitude, p.longitude))
      coords.forEach((c) => {
        bounds.extend(c)
        hasBounds = true
      })

      map.addSource('route-points-src', {
        type: 'geojson',
        data: {
          type: 'Feature',
          properties: {},
          geometry: { type: 'LineString', coordinates: coords },
        },
      })
      map.addLayer({
        id: 'route-points-line',
        type: 'line',
        source: 'route-points-src',
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: {
          'line-color': '#00A6B2',
          'line-width': 4,
          'line-opacity': 0.92,
        },
      })

      // Start/end markers
      const start = coords[0]
      const end = coords[coords.length - 1]
      const startMarker = new maplibregl.Marker({ color: '#10b981' })
        .setLngLat(start)
        .setPopup(new maplibregl.Popup({ offset: 15 }).setHTML('起点'))
        .addTo(map)
      markersRef.current.push(startMarker)
      const endMarker = new maplibregl.Marker({ color: '#00A6B2' })
        .setLngLat(end)
        .setPopup(new maplibregl.Popup({ offset: 15 }).setHTML('终点'))
        .addTo(map)
      markersRef.current.push(endMarker)

      if (hasBounds) {
        if (!hasAnimatedRef.current) {
          hasAnimatedRef.current = true
          map.fitBounds(bounds, { padding: 28, maxZoom: 16, duration: 2000 })
        } else {
          map.fitBounds(bounds, { padding: 28, maxZoom: 16 })
        }
      }
    } else if (points.length === 1) {
      const [wlng, wlat] = toWgs84(points[0].latitude, points[0].longitude)
      const el = document.createElement('div')
      el.style.width = '18px'
      el.style.height = '18px'
      el.style.borderRadius = '50%'
      el.style.backgroundColor = '#00A6B2'
      el.style.border = '3px solid #fff'
      el.style.boxShadow = '0 1px 4px rgba(0,0,0,0.3)'
      const marker = new maplibregl.Marker({ element: el })
        .setLngLat([wlng, wlat])
        .setPopup(
          new maplibregl.Popup({ offset: 15 }).setHTML(
            escapeHtml(points[0].label || '车辆当前位置')
          )
        )
        .addTo(map)
      markersRef.current.push(marker)
      if (!hasAnimatedRef.current) {
        hasAnimatedRef.current = true
        map.flyTo({ center: [wlng, wlat], zoom, duration: 1800, essential: true })
      } else {
        map.jumpTo({ center: [wlng, wlat], zoom })
      }
    } else if (center) {
      const [clng, clat] = toWgs84(center[0], center[1])
      if (!hasAnimatedRef.current) {
        hasAnimatedRef.current = true
        map.flyTo({ center: [clng, clat], zoom, duration: 1800, essential: true })
      } else {
        map.jumpTo({ center: [clng, clat], zoom })
      }
    }
  }, [tracks, points, cityMarkers, center?.[0], center?.[1], zoom, mapReady])

  useEffect(() => {
    renderLayers()
  }, [renderLayers])

  const toggleStyle = () => {
    setStyleKey((k) => (k === 'light' ? 'dark' : 'light'))
  }

  return (
    <div className="relative rounded-xl overflow-hidden border border-slate-800" style={{ height }}>
      <div ref={containerRef} className="w-full h-full" />
      {loading && (
        <div className="absolute inset-0 flex items-center justify-center bg-slate-900/80 z-10">
          <div className="text-center">
            <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-[#00A6B2] mx-auto mb-2"></div>
            <p className="text-slate-400 text-sm">Loading map...</p>
          </div>
        </div>
      )}
      {error && !loading && (
        <div className="absolute inset-0 flex items-center justify-center bg-slate-900/80 z-10">
          <div className="text-center p-4">
            <p className="text-red-400 text-sm mb-2">{error}</p>
            <p className="text-slate-500 text-xs">Check browser console for details.</p>
          </div>
        </div>
      )}
      {mapReady && (
        <button
          onClick={toggleStyle}
          className="absolute top-2.5 right-2.5 z-10 px-2.5 py-1 text-xs rounded-lg bg-[#0B0E11]/85 text-slate-200 border border-slate-700 hover:border-[#00A6B2] transition"
        >
          {styleKey === 'light' ? '切换深色' : '切换浅色'}
        </button>
      )}
    </div>
  )
}
