import axios from 'axios'
import { API } from './location'

export function networkClient(token: string | null) {
  return axios.create({
    baseURL: `${API}/api/network`, timeout: 30000,
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
}

export function networkError(error: unknown) {
  const detail = axios.isAxiosError(error) ? error.response?.data?.detail : undefined
  return typeof detail === 'string' ? detail : 'Không thực hiện được thao tác. Kiểm tra kết nối và thử lại.'
}
