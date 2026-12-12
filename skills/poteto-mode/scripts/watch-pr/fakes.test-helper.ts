import type {
  Check,
  ChecksFastPath,
  CommitRollup,
  GitHubReader,
  OpenPullRequest,
  PrContext,
  PullRequestFacts,
  Repository,
  ReviewThread,
  RollupPage,
} from "./types.ts";
import { parsePrNumber } from "./types.ts";

export interface FakeReaderOptions {
  readonly facts?: Partial<Omit<PullRequestFacts, "context">>;
  readonly fastPath?: ChecksFastPath;
  readonly rollupPages?: readonly RollupPage[];
  readonly threads?: readonly ReviewThread[];
  readonly commitRollups?: readonly CommitRollup[];
  readonly openPullRequests?: readonly OpenPullRequest[];
  readonly origin?: Repository | null;
  readonly current?: PrContext;
}

export interface CheckOverrides {
  readonly description?: string;
  readonly appSlug?: string;
  readonly startedAt?: string;
  readonly databaseId?: number;
  readonly provenanceAttempted?: boolean;
}

export function passingCheck(name = "ci", overrides: CheckOverrides = {}): Check {
  return {
    kind: "passed",
    name,
    reportedState: "SUCCESS",
    description: overrides.description ?? "",
    link: "",
    workflow: "",
    ...(overrides.appSlug === undefined ? {} : { appSlug: overrides.appSlug }),
    ...(overrides.startedAt === undefined
      ? {}
      : { startedAt: overrides.startedAt }),
    ...(overrides.databaseId === undefined
      ? {}
      : { databaseId: overrides.databaseId }),
    ...(overrides.provenanceAttempted === undefined
      ? {}
      : { provenanceAttempted: overrides.provenanceAttempted }),
  };
}

export function pendingCheck(name = "ci", overrides: CheckOverrides = {}): Check {
  return {
    kind: "pending",
    name,
    reportedState: "PENDING",
    description: overrides.description ?? "",
    link: "",
    workflow: "",
    ...(overrides.appSlug === undefined ? {} : { appSlug: overrides.appSlug }),
    ...(overrides.startedAt === undefined
      ? {}
      : { startedAt: overrides.startedAt }),
    ...(overrides.databaseId === undefined
      ? {}
      : { databaseId: overrides.databaseId }),
    ...(overrides.provenanceAttempted === undefined
      ? {}
      : { provenanceAttempted: overrides.provenanceAttempted }),
  };
}

export function skippedCheck(name = "review-bot", overrides: CheckOverrides = {}): Check {
  return {
    kind: "skipped",
    name,
    reportedState: "SKIPPED",
    description: overrides.description ?? "",
    link: "",
    workflow: "",
    ...(overrides.appSlug === undefined ? {} : { appSlug: overrides.appSlug }),
    ...(overrides.startedAt === undefined
      ? {}
      : { startedAt: overrides.startedAt }),
    ...(overrides.databaseId === undefined
      ? {}
      : { databaseId: overrides.databaseId }),
    ...(overrides.provenanceAttempted === undefined
      ? {}
      : { provenanceAttempted: overrides.provenanceAttempted }),
  };
}

export function failedCheck(name = "ci", overrides: CheckOverrides = {}): Check {
  return {
    kind: "failed",
    name,
    reportedState: "FAILURE",
    description: overrides.description ?? "",
    link: "",
    workflow: "",
    ...(overrides.appSlug === undefined ? {} : { appSlug: overrides.appSlug }),
    ...(overrides.startedAt === undefined
      ? {}
      : { startedAt: overrides.startedAt }),
    ...(overrides.databaseId === undefined
      ? {}
      : { databaseId: overrides.databaseId }),
    ...(overrides.provenanceAttempted === undefined
      ? {}
      : { provenanceAttempted: overrides.provenanceAttempted }),
  };
}

export function fakeReader(
  options: FakeReaderOptions = {}
): GitHubReader & { readonly calls: readonly string[] } {
  const calls: string[] = [];
  const context = options.current ?? {
    owner: "owner",
    repo: "repo",
    number: parsePrNumber(1),
  };
  const defaults: PullRequestFacts = {
    context,
    mergeable: "MERGEABLE",
    mergeStateStatus: "CLEAN",
    reviewDecision: "APPROVED",
    headRefOid: "head",
    headRefName: "feature",
    baseRefName: "main",
    state: "OPEN",
    mergedAt: null,
    isDraft: false,
  };
  let page = 0;
  return {
    calls,
    async originRepo() {
      calls.push("originRepo");
      return options.origin === undefined
        ? { owner: "owner", repo: "repo" }
        : options.origin;
    },
    async currentPr(pr) {
      calls.push("currentPr");
      return { ...context, number: pr ?? context.number };
    },
    async pullRequest(requested) {
      calls.push("pullRequest");
      return { ...defaults, ...options.facts, context: requested };
    },
    async openPullRequests() {
      calls.push("openPullRequests");
      return options.openPullRequests ?? [];
    },
    async checksFastPath() {
      calls.push("checksFastPath");
      return options.fastPath ?? { kind: "checks", checks: [passingCheck()] };
    },
    async checkRollupPage(_requested, after) {
      calls.push(`checkRollupPage:${after ?? "null"}`);
      return options.rollupPages?.[page++] ?? { checks: [], endCursor: null };
    },
    async reviewThreads() {
      calls.push("reviewThreads");
      return options.threads ?? [];
    },
    async commitRollups() {
      calls.push("commitRollups");
      return options.commitRollups ?? [{ oid: "head", state: "SUCCESS" }];
    },
  };
}
