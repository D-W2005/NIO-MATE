import React from 'react'
import { VehicleExterior } from '../types'

interface Props {
  data: VehicleExterior | null
}

export const VehicleExteriorCard: React.FC<Props> = ({ data }) => {
  if (!data) return null

  return (
    <img
      src={data.img_url}
      alt={`${data.generation_name} 车辆外观`}
      className="w-3/4 h-auto object-contain object-bottom mx-auto -mb-8"
      loading="lazy"
    />
  )
}
