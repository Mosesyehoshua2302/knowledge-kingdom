import aws_cdk as cdk
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3vectors as s3vectors
from aws_cdk import aws_ssm as ssm
from constructs import Construct

from config import Config
from nag import acknowledge

# Chunks carry these metadata fields, set per document in a `.metadata.json`
# sidecar by the ingestion service. Keys not listed as non-filterable stay
# filterable in S3 Vectors, so all four can be used in query filters.
FILTER_FIELDS = ["user_id", "session_id", "source_type", "version"]
# Bedrock stores the chunk text under this key. It is large, so it cannot be filterable.
# `chunk_id` (the context_pointer) is returned with results but never filtered on.
NON_FILTERABLE = ["AMAZON_BEDROCK_TEXT", "chunk_id"]

# The ingestion service writes one file per chunk under this prefix. The data
# source reads only here, so raw uploads and audio are never ingested.
CHUNK_PREFIX = "chunks/"


class KnowledgeStack(cdk.Stack):
    """Bedrock Knowledge Base on an S3 Vectors index, fed from the documents bucket."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: Config,
        key: kms.IKey,
        bucket: s3.IBucket,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        embedding_arn = f"arn:{self.partition}:bedrock:{self.region}::foundation-model/{cfg.embedding_model_id}"

        # Encrypted with the shared key. SecurityStack grants the S3 Vectors
        # service principal kms:Decrypt on it.
        self.vector_bucket = s3vectors.CfnVectorBucket(
            self,
            "VectorBucket",
            vector_bucket_name=f"{cfg.prefix}-vectors-{self.account}",
            encryption_configuration=s3vectors.CfnVectorBucket.EncryptionConfigurationProperty(
                sse_type="aws:kms", kms_key_arn=key.key_arn
            ),
        )
        self.vector_bucket.apply_removal_policy(cdk.RemovalPolicy.RETAIN)
        self.index = s3vectors.CfnIndex(
            self,
            "VectorIndex",
            index_name="chunks",
            vector_bucket_arn=self.vector_bucket.attr_vector_bucket_arn,
            data_type="float32",
            dimension=cfg.embedding_dimensions,
            distance_metric="cosine",
            metadata_configuration=s3vectors.CfnIndex.MetadataConfigurationProperty(
                non_filterable_metadata_keys=NON_FILTERABLE
            ),
        )
        self.index.apply_removal_policy(cdk.RemovalPolicy.RETAIN)

        self.role = iam.Role(
            self,
            "KnowledgeBaseRole",
            role_name=f"{cfg.prefix}-kb",
            assumed_by=iam.ServicePrincipal(
                "bedrock.amazonaws.com",
                conditions={
                    "StringEquals": {"aws:SourceAccount": self.account},
                    "ArnLike": {
                        "aws:SourceArn": f"arn:{self.partition}:bedrock:{self.region}:{self.account}:knowledge-base/*"
                    },
                },
            ),
        )
        self.role.add_to_policy(iam.PolicyStatement(actions=["bedrock:InvokeModel"], resources=[embedding_arn]))
        self.role.add_to_policy(
            iam.PolicyStatement(
                actions=["s3:ListBucket"],
                resources=[bucket.bucket_arn],
                conditions={"StringLike": {"s3:prefix": [f"{CHUNK_PREFIX}*"]}},
            )
        )
        self.role.add_to_policy(
            iam.PolicyStatement(actions=["s3:GetObject"], resources=[bucket.arn_for_objects(f"{CHUNK_PREFIX}*")])
        )
        self.role.add_to_policy(
            iam.PolicyStatement(actions=["kms:Decrypt", "kms:GenerateDataKey"], resources=[key.key_arn])
        )
        self.role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "s3vectors:GetIndex",
                    "s3vectors:PutVectors",
                    "s3vectors:GetVectors",
                    "s3vectors:QueryVectors",
                    "s3vectors:DeleteVectors",
                    "s3vectors:ListVectors",
                ],
                resources=[self.index.attr_index_arn],
            )
        )

        self.knowledge_base = bedrock.CfnKnowledgeBase(
            self,
            "KnowledgeBase",
            name=f"{cfg.prefix}-kb",
            description="Resume and job description chunks, filtered by user_id and version.",
            role_arn=self.role.role_arn,
            knowledge_base_configuration=bedrock.CfnKnowledgeBase.KnowledgeBaseConfigurationProperty(
                type="VECTOR",
                vector_knowledge_base_configuration=bedrock.CfnKnowledgeBase.VectorKnowledgeBaseConfigurationProperty(
                    embedding_model_arn=embedding_arn,
                    embedding_model_configuration=bedrock.CfnKnowledgeBase.EmbeddingModelConfigurationProperty(
                        bedrock_embedding_model_configuration=bedrock.CfnKnowledgeBase.BedrockEmbeddingModelConfigurationProperty(
                            dimensions=cfg.embedding_dimensions,
                            embedding_data_type="FLOAT32",
                        )
                    ),
                ),
            ),
            storage_configuration=bedrock.CfnKnowledgeBase.StorageConfigurationProperty(
                type="S3_VECTORS",
                s3_vectors_configuration=bedrock.CfnKnowledgeBase.S3VectorsConfigurationProperty(
                    index_arn=self.index.attr_index_arn
                ),
            ),
        )
        # The role's policy must exist before Bedrock validates access.
        self.knowledge_base.node.add_dependency(self.role)

        self.data_source = bedrock.CfnDataSource(
            self,
            "DocumentsSource",
            name=f"{cfg.prefix}-documents",
            knowledge_base_id=self.knowledge_base.attr_knowledge_base_id,
            data_source_configuration=bedrock.CfnDataSource.DataSourceConfigurationProperty(
                type="S3",
                s3_configuration=bedrock.CfnDataSource.S3DataSourceConfigurationProperty(
                    bucket_arn=bucket.bucket_arn,
                    inclusion_prefixes=[CHUNK_PREFIX],
                ),
            ),
            server_side_encryption_configuration=bedrock.CfnDataSource.ServerSideEncryptionConfigurationProperty(
                kms_key_arn=key.key_arn
            ),
            vector_ingestion_configuration=bedrock.CfnDataSource.VectorIngestionConfigurationProperty(
                # Files are already one chunk each, split by section so the
                # chunk ids stay stable. Bedrock must not split them again.
                chunking_configuration=bedrock.CfnDataSource.ChunkingConfigurationProperty(
                    chunking_strategy="NONE"
                )
            ),
        )

        # Model IDs come from context; agents read them from here.
        ssm.StringParameter(self, "ModelId", parameter_name=f"/{cfg.prefix}/model-id", string_value=cfg.model_id)
        ssm.StringParameter(
            self,
            "EmbeddingModelId",
            parameter_name=f"/{cfg.prefix}/embedding-model-id",
            string_value=cfg.embedding_model_id,
        )

        acknowledge(
            self.role,
            "AwsSolutions-IAM5",
            "The role reads every user's chunk files under chunks/, which is how one shared index is fed. Per-user isolation comes from the metadata filter in agents/shared/retrieval.py.",
        )
