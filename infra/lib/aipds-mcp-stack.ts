import * as cdk from 'aws-cdk-lib';
import { Construct } from 'constructs';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as kms from 'aws-cdk-lib/aws-kms';
import * as ssm from 'aws-cdk-lib/aws-ssm';
import { INSTANCE_PARAMS } from './instance-params';

// MCP document import (backend/aipds/mcp/): what the backend needs beyond HostingStack.
//
// - **The token key.** A refresh token opens a user's Jira or Confluence, so the backend never stores one in the
//   clear (backend/aipds/mcp/tokens.py: a fresh data key per record, AES-GCM). The role may use the key only with
//   the encryption context the backend sets, so the grant cannot be borrowed to decrypt anything else with it. The
//   key outlives the stack (RETAIN): deleting it would make every stored token unreadable.
// - **The `mcp/` prefix of the artifact bucket** (the server registry and the sealed tokens). The shared backend
//   policy lists it too (lib/backend-permissions.ts), but a running instance role gets that only from a
//   HostingStack deploy.
// - **The key ARN in SSM** (/aipds/mcp-kms-key-arn), which infra/scripts/aipds-harden sync_mcp writes into the
//   backend unit with the app origin.
//
// **Why its own stack, not HostingStack.** Deploying HostingStack can replace the EC2 instance (AMI not pinned,
// userDataCausesReplacement), so what the instance turns on after boot lives in stacks that only reference
// HostingStack's role (lib/sandbox-stacks.ts). The key was first put in HostingStack; a running environment then
// had the new backend without the key or the bucket permission (every MCP request failed with AccessDenied), and
// the only fix on offer was a HostingStack deploy that also replaced the instance.

export interface McpStackProps extends cdk.StackProps {
  /** HostingStack's instance role. */
  instanceRoleArn: string;
  /** DrillStack's artifact bucket. */
  bucketArn: string;
}

/** The KMS encryption context `purpose` the backend sets (backend/aipds/mcp/tokens.py `_PURPOSE`). */
export const MCP_TOKEN_PURPOSE = 'aipds-mcp-token';

export class AipdsMcpStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: McpStackProps) {
    super(scope, id, props);
    // The id must differ from the other stacks' — the inline policy name on the imported role comes from this path
    // (test/instance-params.assert.ts).
    const instanceRole = iam.Role.fromRoleArn(this, 'McpInstanceRole', props.instanceRoleArn, {
      mutable: true,
    });

    const tokenKey = new kms.Key(this, 'McpTokenKey', {
      description: "AI-PDS: seals users' MCP OAuth tokens (mcp/tokens/ in the artifact bucket).",
      enableKeyRotation: true,
      removalPolicy: cdk.RemovalPolicy.RETAIN,
    });
    instanceRole.addToPrincipalPolicy(new iam.PolicyStatement({
      actions: ['kms:GenerateDataKey', 'kms:Decrypt'],
      resources: [tokenKey.keyArn],
      conditions: { StringEquals: { 'kms:EncryptionContext:purpose': MCP_TOKEN_PURPOSE } },
    }));

    instanceRole.addToPrincipalPolicy(new iam.PolicyStatement({
      actions: ['s3:GetObject', 's3:PutObject', 's3:DeleteObject'],
      resources: [`${props.bucketArn}/mcp/*`],
    }));
    instanceRole.addToPrincipalPolicy(new iam.PolicyStatement({
      actions: ['s3:ListBucket'],
      resources: [props.bucketArn],
      conditions: { StringLike: { 's3:prefix': ['mcp/*'] } },
    }));

    const param = new ssm.StringParameter(this, 'McpKmsKeyParam', {
      parameterName: INSTANCE_PARAMS.mcpKmsKeyArn,
      stringValue: tokenKey.keyArn,
      description: 'AI-PDS MCP token key; read by infra/scripts/aipds-harden (backend AIPDS_MCP_KMS_KEY_ID).',
    });
    param.grantRead(instanceRole);
  }
}
