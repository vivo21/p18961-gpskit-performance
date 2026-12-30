export interface Point {
  id: number;
  ts: string;
  lat: number;
  lon: number;
  speed_kmh: number;
  heading: number | null;
  mileage_km: number | null;
}

export interface Vehicle {
  id: number;
  plate_no: string;
  driver_name: string;
  fleet: string;
  model: string | null;
  online: boolean;
  latest: Point | null;
}

export interface VehiclePage {
  items: Vehicle[];
  total: number;
  limit: number;
  offset: number;
}

export interface TrajectoryResponse {
  vehicle_id: number;
  start: string;
  end: string;
  limit: number;
  downsampled: boolean;
  points: Point[];
  next_cursor: string | null;
}

export interface TrackResponse {
  vehicle_id: number;
  start: string;
  end: string;
  downsampled: boolean;
  count: number;
  points: Point[];
}

export interface SummaryDay {
  stat_date: string;
  distance_km: number;
  stop_seconds: number;
  overspeed_count: number;
  point_count: number;
  max_speed_kmh: number | null;
}

export interface SummaryResponse {
  vehicle_id: number;
  from_date: string;
  to_date: string;
  days: SummaryDay[];
}

export interface RecomputeResponse {
  vehicle_id: number;
  from_date: string;
  to_date: string;
  rows: number;
  dates: string[];
}
