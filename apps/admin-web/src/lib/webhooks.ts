export type DeliveryStatus = "pending" | "failing" | "delivered" | "abandoned";
export interface Subscription {
  id:string;url:string;events:string[];status:string;description:string|null;
  consecutive_failures:number;last_success_at:string|null;
}
export interface RecoveryReceipt {
  receipt_id:string;delivery_id:string;request_reference:string;
  queued_at:string;previous_attempts:number;delivery_id_preserved:true;
}
export interface Delivery {
  id:string;subscription_id:string;event:string;status:DeliveryStatus;attempts:number;
  last_attempt_at:string|null;next_attempt_at:string|null;last_response_status:number|null;
  created_at:string;recovery_blocked:string|null;recovery_receipt:RecoveryReceipt|null;
}
export function endpointLabel(value:string):string {
  try { return new URL(value).hostname; } catch { return "—"; }
}
