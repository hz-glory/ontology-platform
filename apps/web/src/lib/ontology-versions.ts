export type RollbackVersionRequest = {
  tenant: string;
  project: string;
  version: number;
  revision: number | null;
};

export type RollbackVersionResult = {
  ok: boolean;
  message: string;
  code?: string;
  requestId?: string;
  conflict?: boolean;
  revision?: number;
  version?: number;
};
