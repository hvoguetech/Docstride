// Shared TypeScript types

// User types
export interface User {
  id: string;
  username: string;
  email: string;
  avatarUrl?: string;
  createdAt: string;
  updatedAt: string;
}

// Repository types
export interface Repository {
  id: string;
  ownerId: string;
  name: string;
  description?: string;
  visibility: 'public' | 'private';
  createdAt: string;
  updatedAt: string;
  owner?: User;
}

// Auth types
export interface AuthResponse {
  accessToken: string;
  refreshToken: string;
  user: User;
}

// API response types
export interface ApiResponse<T = any> {
  data: T;
  meta?: {
    page?: number;
    perPage?: number;
    total?: number;
  };
}

export interface ApiError {
  error: {
    code: string;
    message: string;
    details?: any;
  };
}