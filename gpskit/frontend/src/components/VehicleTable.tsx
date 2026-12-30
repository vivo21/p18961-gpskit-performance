import type { Vehicle } from '../types';

export interface VehicleTableProps {
  vehicles: Vehicle[];
  selectedId: number | null;
  onSelect: (id: number) => void;
}

export function VehicleTable({ vehicles, selectedId, onSelect }: VehicleTableProps) {
  if (vehicles.length === 0) {
    return <p role="status">暂无车辆数据</p>;
  }
  return (
    <table className="vehicle-table" aria-label="车辆列表">
      <thead>
        <tr>
          <th>号牌</th>
          <th>司机</th>
          <th>车队</th>
          <th>状态</th>
          <th>最近位置</th>
        </tr>
      </thead>
      <tbody>
        {vehicles.map((vehicle) => (
          <tr key={vehicle.id} aria-selected={selectedId === vehicle.id}>
            <td>
              <button
                type="button"
                className="link-button"
                aria-pressed={selectedId === vehicle.id}
                onClick={() => onSelect(vehicle.id)}
              >
                {vehicle.plate_no}
              </button>
            </td>
            <td>{vehicle.driver_name}</td>
            <td>{vehicle.fleet === 'north' ? '北区' : '南区'}</td>
            <td>{vehicle.online ? '在线' : '离线'}</td>
            <td>
              {vehicle.latest ? `${vehicle.latest.ts} · ${vehicle.latest.lat.toFixed(4)}, ${vehicle.latest.lon.toFixed(4)}` : '暂无上报'}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
