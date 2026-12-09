// Phone companion status as Settings › Phone shows it (main -> renderer).
export interface CompanionPhone {
  id: string;
  name: string;
  pairedAt: number;
  lastSeen: number | null;
  online: boolean;
}

export interface CompanionStatus {
  on: boolean;
  /** this build can use it at all */
  available: boolean;
  /** the relay socket */
  relay: 'off' | 'connecting' | 'online' | 'offline';
  error: string | null;
  relayUrl: string;
  phones: CompanionPhone[];
  /** an open QR code: the link and when it stops working (ms) */
  pairing: { link: string; expires: number } | null;
}
