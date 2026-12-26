// Short names for the generated API types. Never hand-write a type the backend already defines.
import type { components } from "./schema";

type Schemas = components["schemas"];

export type Principal = Schemas["TenantUserPrincipal"] | Schemas["PlatformAdminPrincipal"];
export type TenantUser = Schemas["TenantUserPrincipal"];
export type LoginRequest = Schemas["LoginRequest"];
export type LoginResponse = Schemas["LoginResponse"];

export type WorkflowSummary = Schemas["WorkflowSummary"];
export type WorkflowDetail = Schemas["WorkflowDetail"];
export type DraftSaved = Schemas["DraftSaved"];
export type GraphIssue = Schemas["GraphIssueOut"];
export type ValidationResult = Schemas["ValidationResult"];
export type Version = Schemas["VersionOut"];
export type Graph = Schemas["Graph"];
export type GraphNode =
  | Schemas["TriggerNode"]
  | Schemas["ConditionNode"]
  | Schemas["WebhookNode"]
  | Schemas["TaskNode"];
export type NodeType = GraphNode["type"];
export type GraphEdge = Schemas["Edge"];
export type Rule = Schemas["Rule"];
export type RuleGroup = Schemas["RuleGroup"];
export type Operator = Rule["op"];
export type WebhookConfig = Schemas["WebhookConfig"];
export type TaskConfig = Schemas["TaskConfig"];

export type RunStatus = Schemas["RunSummary"]["status"];
export type RunSummary = Schemas["RunSummary"];
export type RunPage = Schemas["RunPage"];
export type RunDetail = Schemas["RunDetail"];
export type RunStep = Schemas["RunStep"];
export type ManualRunStarted = Schemas["ManualRunStarted"];
export type Overview = Schemas["OverviewOut"];
export type RunCounts = Schemas["RunCounts"];

export type TaskSummary = Schemas["TaskSummary"];
export type TaskDetail = Schemas["TaskDetail"];
export type TaskStatus = TaskSummary["status"];
export type TaskDecision = Schemas["TaskDecision"];
export type TaskDecisionResult = Schemas["TaskDecisionResult"];
export type TaskField = Schemas["TaskField"];
export type FieldType = TaskField["type"];
export type TaskType = Schemas["TaskTypeOut"];
export type TaskTypeCreate = Schemas["TaskTypeCreate"];
export type TaskTypeUpdate = Schemas["TaskTypeUpdate"];
export type FileOut = Schemas["FileOut"];
export type Notification = Schemas["NotificationOut"];
export type NotificationList = Schemas["NotificationList"];

export type User = Schemas["UserOut"];
export type UserCreate = Schemas["UserCreate"];
export type UserUpdate = Schemas["UserUpdate"];
export type Role = User["role"];
export type TenantSettings = Schemas["TenantSettings"];
export type TenantSettingsUpdate = Schemas["TenantSettingsUpdate"];
export type AuditEntry = Schemas["AuditEntry"];
export type AuditPage = Schemas["AuditPage"];

export type Tenant = Schemas["TenantOut"];
export type TenantCreate = Schemas["TenantCreate"];
export type TenantCreated = Schemas["TenantCreated"];

export type AiStatus = Schemas["AiStatus"];
export type AiSession = Schemas["AiSessionOut"];
export type AiMessage = Schemas["AiMessage"];
export type AiQuestion = Schemas["AiQuestion"];
export type AiProposal = Schemas["AiProposal"];
export type AiAccepted = Schemas["AiAccepted"];
