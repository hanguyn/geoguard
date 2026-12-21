import type { Coordinates, EvaluationResult } from './types'
import { offsetNorth } from './location'

export type DemoConfiguration = {
  target: Coordinates
  simulation: Coordinates
  accuracy: string
  profile: string
}

export type DemoScenario = {
  id: string
  title: string
  explanation: string
  expected: EvaluationResult['status'] | 'Đã dừng'
  warning: boolean
  kind: 'run' | 'ttl' | 'stop'
  configuration: DemoConfiguration
}

const target = { latitude: 10.7546, longitude: 106.683 }
const hanoi = { latitude: 21.0285, longitude: 105.8542 }

function configuration(distance: number, accuracy = '10', profile = 'none'): DemoConfiguration {
  return { target, simulation: offsetNorth(target, distance), accuracy, profile }
}

export const demoScenarios: DemoScenario[] = [
  {
    id: 'TC02', title: 'Trong vùng', explanation: 'Điểm cách tâm 30 m, sai số 10 m. Khoảng sai số nằm hoàn toàn trong 100 m.',
    expected: 'Trong vùng', warning: false, kind: 'run', configuration: configuration(30),
  },
  {
    id: 'TC04', title: 'Sát ranh giới', explanation: 'Điểm cách tâm 95 m, sai số 10 m. Khoảng [85, 105] m giao ranh giới.',
    expected: 'Cần xác minh', warning: false, kind: 'run', configuration: configuration(95),
  },
  {
    id: 'TC03', title: 'Ngoài vùng', explanation: 'Điểm cách tâm 180 m, sai số 10 m. Toàn bộ khoảng sai số nằm ngoài vùng.',
    expected: 'Ngoài vùng', warning: false, kind: 'run', configuration: configuration(180),
  },
  {
    id: 'TC01', title: 'Đổi địa điểm xa', explanation: 'Thay điểm mô phỏng sang Hà Nội, kiểm thử với tâm ở TP.HCM.',
    expected: 'Ngoài vùng', warning: false, kind: 'run',
    configuration: { ...configuration(30), simulation: hanoi },
  },
  {
    id: 'TC06', title: 'Lệch GeoIP', explanation: 'Điểm mô phỏng trong vùng TP.HCM, GeoIP mẫu Hà Nội. Cảnh báo GeoIP được xét độc lập.',
    expected: 'Trong vùng', warning: true, kind: 'run', configuration: configuration(30, '10', 'hanoi-vnpt'),
  },
  {
    id: 'TC14', title: 'Thiếu sai số', explanation: 'Để trống a dù điểm nằm gần tâm. Hệ thống chưa đủ dữ kiện để kết luận.',
    expected: 'Cần xác minh', warning: false, kind: 'run', configuration: configuration(30, ''),
  },
  {
    id: 'TC15', title: 'Dữ liệu hết hạn', explanation: 'Bắt đầu phiên, chờ trên 60 giây, rồi đánh giá chính phiên đó để kiểm tra TTL thật.',
    expected: 'Cần xác minh', warning: false, kind: 'ttl', configuration: configuration(30),
  },
  {
    id: 'TC07', title: 'Dừng mô phỏng', explanation: 'Bắt đầu phiên rồi dừng. Trang điểm danh dùng GPS nếu có hoặc chờ vị trí mới.',
    expected: 'Đã dừng', warning: false, kind: 'stop', configuration: configuration(30),
  },
]
