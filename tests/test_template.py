"""template.yaml 의 구조 검사.

`sam validate --lint` 를 대신하지는 않는다. 이 테스트는 완료 판정에 적힌
"업무 Lambda가 정확히 두 개이며 세 API 경로가 의도한 함수로 연결된다"와
실행 역할의 허용 범위를 코드로 고정해 둔 것이다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml 이 없으면 템플릿 구조 검사를 건너뜁니다")

TEMPLATE = Path(__file__).resolve().parents[1] / "template.yaml"


class CfnLoader(yaml.SafeLoader):
    """CloudFormation 단축 태그(!Ref, !Sub …)를 값으로 읽어 들인다."""


def _tag(loader: yaml.Loader, suffix: str, node: yaml.Node):
    name = "Fn::" + suffix if suffix not in ("Ref", "Condition") else suffix
    if isinstance(node, yaml.ScalarNode):
        return {name: loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {name: loader.construct_sequence(node, deep=True)}
    return {name: loader.construct_mapping(node, deep=True)}


CfnLoader.add_multi_constructor("!", _tag)


@pytest.fixture(scope="module")
def template() -> dict:
    return yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)


@pytest.fixture(scope="module")
def resources(template: dict) -> dict:
    return template["Resources"]


def _of_type(resources: dict, kind: str) -> dict:
    return {name: body for name, body in resources.items() if body.get("Type") == kind}


def test_there_are_exactly_three_business_lambdas(resources: dict):
    """접수 · 제작 · 조회. 제작이 따로 있는 이유는 API Gateway 의 30초 제한이다."""
    functions = _of_type(resources, "AWS::Serverless::Function")
    assert sorted(functions) == [
        "BuildFolderFunction",
        "GenerateFolderFunction",
        "GetFolderFunction",
    ]


def test_each_function_has_its_own_execution_role(resources: dict):
    roles = _of_type(resources, "AWS::IAM::Role")
    assert sorted(roles) == ["BuildFolderRole", "GenerateFolderRole", "GetFolderRole"]

    used = {
        name: resources[name]["Properties"]["Role"]
        for name in ("GenerateFolderFunction", "BuildFolderFunction", "GetFolderFunction")
    }
    assert used["GenerateFolderFunction"] == {"Fn::GetAtt": "GenerateFolderRole.Arn"}
    assert used["BuildFolderFunction"] == {"Fn::GetAtt": "BuildFolderRole.Arn"}
    assert used["GetFolderFunction"] == {"Fn::GetAtt": "GetFolderRole.Arn"}
    assert len(set(json.dumps(v, sort_keys=True) for v in used.values())) == 3


def test_the_api_routes_point_at_the_intended_function(resources: dict):
    routes: dict[str, str] = {}
    for name in ("GenerateFolderFunction", "GetFolderFunction"):
        for event in resources[name]["Properties"]["Events"].values():
            assert event["Type"] == "HttpApi"
            properties = event["Properties"]
            routes[f"{properties['Method']} {properties['Path']}"] = name

    assert routes == {
        "POST /folders": "GenerateFolderFunction",
        "POST /folders/{requestId}/regenerate": "GenerateFolderFunction",
        # X-5: 참고 자료 업로드 주소 발급. 파일 본문은 이 길을 지나지 않는다.
        "POST /uploads": "GenerateFolderFunction",
        "GET /folders/{requestId}": "GetFolderFunction",
    }


def _statements(resources: dict, role: str) -> list[dict]:
    policies = resources[role]["Properties"]["Policies"]
    out = []
    for policy in policies:
        for s in policy["PolicyDocument"]["Statement"]:
            # 조건부 문장 (!If [조건, 문장, NoValue]) 은 켜졌을 때의 문장으로 본다.
            if isinstance(s, dict) and "Fn::If" in s:
                s = s["Fn::If"][1]
            out.append(s)
    return out


def test_only_the_build_role_can_read_the_secret(resources: dict):
    """AI 키는 제작 함수만 읽는다.

    접수와 조회는 AI 를 부르지 않는다. 접수가 AI 를 기다리지 않게 되면서 키를
    읽을 이유도 없어졌으므로 권한을 뺐다.
    """
    build = _statements(resources, "BuildFolderRole")
    secret_statements = [s for s in build if "secretsmanager:GetSecretValue" in json.dumps(s["Action"])]
    # 첫 AI 의 키 하나 + 두 번째 AI 의 키 하나 (2026-12-06). 그 밖의 비밀은 못 읽는다.
    assert len(secret_statements) == 2
    assert secret_statements[0]["Resource"] == {"Ref": "AnthropicSecretArn"}
    assert secret_statements[1]["Resource"] == {
        "Fn::Sub": "arn:${AWS::Partition}:secretsmanager:${AWS::Region}:${AWS::AccountId}:secret:${FallbackSecretName}-*"
    }

    for role in ("GenerateFolderRole", "GetFolderRole"):
        assert "secretsmanager" not in json.dumps(_statements(resources, role)), (
            f"{role} 에 비밀 접근 권한이 있으면 안 된다"
        )


def test_the_get_role_cannot_write_anything(resources: dict):
    actions = json.dumps([s["Action"] for s in _statements(resources, "GetFolderRole")])
    for forbidden in ("s3:PutObject", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"):
        assert forbidden not in actions, f"조회 함수에 {forbidden} 권한이 있으면 안 된다"
    assert "s3:GetObject" in actions and "dynamodb:Query" in actions


def test_s3_access_is_limited_to_the_request_prefixes(resources: dict):
    """역할마다 닿을 수 있는 경로가 다르다.

    접수는 설문(input.json)만 쓰고 ZIP 은 못 쓴다. 제작만 ZIP 을 쓴다.
    """
    # X-5 뒤로 역할마다 여러 경로를 가질 수 있다. 목록에 없는 경로가 하나라도
    # 있으면 떨어진다. uploads/ 는 참고 자료 원본이 머무는 곳이다.
    allowed_get = {
        "GenerateFolderRole": [{"Fn::Sub": "${DataBucket.Arn}/requests/*/agent-folder.zip"}],
        "GetFolderRole": [{"Fn::Sub": "${DataBucket.Arn}/requests/*/agent-folder.zip"}],
        "BuildFolderRole": [
            {"Fn::Sub": "${DataBucket.Arn}/requests/*/input.json"},
            {"Fn::Sub": "${DataBucket.Arn}/uploads/*"},
        ],
    }
    allowed_put = {
        "GenerateFolderRole": [
            {"Fn::Sub": "${DataBucket.Arn}/requests/*/input.json"},
            {"Fn::Sub": "${DataBucket.Arn}/uploads/*"},
        ],
        "BuildFolderRole": [{"Fn::Sub": "${DataBucket.Arn}/requests/*"}],
    }
    for role in ("GenerateFolderRole", "GetFolderRole", "BuildFolderRole"):
        for statement in _statements(resources, role):
            actions = json.dumps(statement["Action"])
            if "s3:GetObject" in actions:
                assert statement["Resource"] in allowed_get[role], f"{role} 의 GetObject 범위"
            if "s3:PutObject" in actions:
                assert role in allowed_put, f"{role} 에 쓰기 권한이 있으면 안 된다"
                assert statement["Resource"] in allowed_put[role], f"{role} 의 PutObject 범위"
    # 조회 역할에는 쓰기도 업로드 읽기도 없다.
    get_actions = json.dumps([s["Action"] for s in _statements(resources, "GetFolderRole")])
    assert "s3:PutObject" not in get_actions


def test_both_roles_can_only_write_their_own_log_group(resources: dict):
    for role, expected in (
        ("GenerateFolderRole", "generate-folder"),
        ("GetFolderRole", "get-folder"),
    ):
        log_statements = [
            s for s in _statements(resources, role) if "logs:PutLogEvents" in json.dumps(s["Action"])
        ]
        assert len(log_statements) == 1
        assert expected in log_statements[0]["Resource"]["Fn::Sub"]


def test_both_buckets_block_public_access_and_data_expires(resources: dict):
    for bucket in ("WebBucket", "DataBucket"):
        block = resources[bucket]["Properties"]["PublicAccessBlockConfiguration"]
        assert all(block.values()) and len(block) == 4

    lifecycle = resources["DataBucket"]["Properties"]["LifecycleConfiguration"]["Rules"]
    expire = next(rule for rule in lifecycle if rule["Id"] == "expire-requests")
    assert expire["ExpirationInDays"] == {"Ref": "RetentionDays"}
    # 이전 객체 버전도 같은 기간에 정리한다
    assert expire["NoncurrentVersionExpiration"]["NoncurrentDays"] == {"Ref": "RetentionDays"}
    assert resources["DataBucket"]["Properties"]["VersioningConfiguration"]["Status"] == "Enabled"


def test_the_web_bucket_is_only_reachable_through_cloudfront(resources: dict):
    statement = resources["WebBucketPolicy"]["Properties"]["PolicyDocument"]["Statement"][0]
    assert statement["Principal"] == {"Service": "cloudfront.amazonaws.com"}
    assert "AWS:SourceArn" in statement["Condition"]["StringEquals"]
    distribution = resources["WebDistribution"]["Properties"]["DistributionConfig"]
    assert distribution["Origins"][0]["OriginAccessControlId"] == {
        "Fn::GetAtt": "WebOriginAccessControl.Id"
    }
    assert distribution["DefaultCacheBehavior"]["ViewerProtocolPolicy"] == "redirect-to-https"


def test_the_table_has_a_ttl_and_the_log_groups_have_a_retention(resources: dict):
    ttl = resources["RequestTable"]["Properties"]["TimeToLiveSpecification"]
    assert ttl == {"AttributeName": "expiresAt", "Enabled": True}
    for group in ("GenerateFolderLogGroup", "GetFolderLogGroup", "ApiAccessLogGroup"):
        assert resources[group]["Properties"]["RetentionInDays"] == {"Ref": "LogRetentionDays"}


def test_the_api_is_throttled_and_cors_is_limited_to_the_deployed_origin(resources: dict):
    api = resources["HttpApi"]["Properties"]
    assert api["DefaultRouteSettings"]["ThrottlingRateLimit"] == {"Ref": "ApiRateLimit"}
    assert api["DefaultRouteSettings"]["ThrottlingBurstLimit"] == {"Ref": "ApiBurstLimit"}
    origins = json.dumps(api["CorsConfiguration"]["AllowOrigins"])
    assert "WebDistribution.DomainName" in origins
    assert "*" not in origins


def test_no_secret_value_is_in_the_template(template: dict):
    text = TEMPLATE.read_text(encoding="utf-8")
    assert "sk-ant" not in text
    parameters = template["Parameters"]
    assert "AnthropicSecretArn" in parameters and "ModelId" in parameters
    # 키가 아니라 ARN만 받는다
    assert parameters["AnthropicSecretArn"]["Type"] == "String"
    assert "NoEcho" not in json.dumps(parameters["AnthropicSecretArn"])


def test_the_model_id_and_limits_are_injected_as_environment_variables(resources: dict):
    accept = resources["GenerateFolderFunction"]["Properties"]["Environment"]["Variables"]
    assert accept["DAILY_GENERATION_LIMIT"] == {"Ref": "DailyGenerationLimit"}
    assert accept["DOWNLOAD_URL_TTL"] == {"Ref": "DownloadUrlTtlSeconds"}
    assert accept["MAX_INPUT_TOKENS"] == 6000
    assert accept["BUILD_QUEUE_URL"] == {"Ref": "BuildQueue"}
    # 접수는 AI 를 부르지 않는다.
    assert "SECRET_ARN" not in accept

    build = resources["BuildFolderFunction"]["Properties"]["Environment"]["Variables"]
    assert build["MODEL_ID"] == {"Ref": "ModelId"}
    assert build["SECRET_ARN"] == {"Ref": "AnthropicSecretArn"}
    assert build["MAX_OUTPUT_TOKENS"] == 2000

    get_env = resources["GetFolderFunction"]["Properties"]["Environment"]["Variables"]
    assert "SECRET_ARN" not in get_env and "MODEL_ID" not in get_env


def test_the_outputs_name_what_the_readme_needs(template: dict):
    outputs = template["Outputs"]
    for key in (
        "WebUrl",
        "ApiBaseUrl",
        "WebBucketName",
        "DataBucketName",
        "GenerateFolderFunctionName",
        "GetFolderFunctionName",
        "DistributionId",
    ):
        assert key in outputs

def test_the_layer_is_laid_out_the_way_sam_builds_it(resources: dict):
    """레이어 아티팩트가 python/agentfolder 가 되도록 ContentUri 를 고정한다.

    ContentUri 아래에 python/ 을 직접 두면 sam build 가 python/python/agentfolder 로
    이중 중첩해 /opt/python 에서 import 가 되지 않는다.
    """
    layer = resources["CommonLayer"]
    assert layer["Metadata"]["BuildMethod"] == "python3.13"
    assert layer["Properties"]["ContentUri"] == "src/layers/common"

    content_root = TEMPLATE.parent / "src" / "layers" / "common"
    assert (content_root / "agentfolder" / "__init__.py").is_file()
    assert not (content_root / "python").exists(), "ContentUri 아래 python/ 이 있으면 안 된다"
    # 빌더가 읽는 매니페스트는 Windows(cp949)에서도 열려야 하므로 ASCII 로 둔다
    manifest = content_root / "requirements.txt"
    assert manifest.is_file()
    assert manifest.read_bytes().decode("ascii")


def test_build_and_deploy_inputs_are_ascii_only():
    """SAM 이 플랫폼 기본 코덱으로 읽는 파일들.

    한글 주석이 들어가면 Windows(cp949)에서 다음처럼 깨진다.
      sam build  -> PythonPipBuilder:ResolveDependencies ... 'cp949' codec can't decode
      sam deploy -> UnicodeDecodeError: 'cp949' codec can't decode byte ...
    둘 다 실제로 겪은 실패라 테스트로 고정한다.
    """
    for relative in (
        "src/layers/common/requirements.txt",
        "src/generate_folder/requirements.txt",
        "src/get_folder/requirements.txt",
        "samconfig.toml.example",
    ):
        data = (TEMPLATE.parent / relative).read_bytes()
        data.decode("ascii")  # 실패하면 테스트가 떨어진다

    local = TEMPLATE.parent / "samconfig.toml"
    if local.is_file():  # 배포한 사람 PC에만 있는 파일
        local.read_bytes().decode("ascii")


def test_the_model_sdk_is_pinned(resources: dict):
    """버전을 열어 두면 httpx -> httpx2 같은 의존성 교체가 배포 뒤에 터진다."""
    text = (TEMPLATE.parent / "src" / "generate_folder" / "requirements.txt").read_text("ascii")
    assert "anthropic==" in text, "anthropic 버전을 고정해 둔다"
    # 조회 함수에는 모델 SDK가 들어가지 않는다
    get_requirements = (TEMPLATE.parent / "src" / "get_folder" / "requirements.txt").read_text("ascii")
    installed = [
        line.strip()
        for line in get_requirements.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert installed == [], "조회 함수에는 설치할 패키지가 없다"


def test_the_provider_is_a_parameter_with_anthropic_as_the_default(template: dict, resources: dict):
    """지시서가 명시한 anthropic 이 기본값이어야 한다. gemini 는 선택지일 뿐이다."""
    provider = template["Parameters"]["Provider"]
    assert provider["Default"] == "anthropic"
    assert sorted(provider["AllowedValues"]) == ["anthropic", "gemini"]

    env = resources["BuildFolderFunction"]["Properties"]["Environment"]["Variables"]
    assert env["MODEL_PROVIDER"] == {"Ref": "Provider"}
    # 접수·조회는 모델을 부르지 않으므로 공급자 설정이 없어야 한다
    for name in ("GenerateFolderFunction", "GetFolderFunction"):
        other = resources[name]["Properties"]["Environment"]["Variables"]
        assert "MODEL_PROVIDER" not in other


def test_cors_configuration_has_no_condition_function(resources: dict):
    """CorsConfiguration 안에 !If 를 넣으면 SAM이 CORS 블록을 통째로 망가뜨린다.

    실제로 겪은 증상: 배포된 API의 CorsConfiguration 이 null 이 되고, 브라우저가
    "Response to preflight request doesn't pass access control check" 로 막힌다.
    """
    cors = resources["HttpApi"]["Properties"]["CorsConfiguration"]
    serialized = json.dumps(cors)
    assert "Fn::If" not in serialized, "CorsConfiguration 에는 조건 함수를 쓰지 않는다"
    assert cors["AllowOrigins"] == [{"Fn::Sub": "https://${WebDistribution.DomainName}"}]
    assert "*" not in serialized


def test_the_sam_transform_emits_a_real_cors_block():
    """SAM 변환을 돌려 x-amazon-apigateway-cors 가 제대로 나오는지 본다.

    samtranslator 가 설치된 환경에서만 돈다 (sam CLI 와 함께 들어온다).
    """
    samtranslator = pytest.importorskip(
        "samtranslator", reason="samtranslator 가 없으면 SAM 변환 검사를 건너뜁니다"
    )
    from samtranslator.translator.transform import transform

    template = yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)
    for resource in template["Resources"].values():
        if resource.get("Type") == "AWS::Serverless::Function":
            resource["Properties"]["CodeUri"] = "s3://dummy-bucket/dummy.zip"
        if resource.get("Type") == "AWS::Serverless::LayerVersion":
            resource["Properties"]["ContentUri"] = "s3://dummy-bucket/layer.zip"

    class StubPolicyLoader:
        def load(self):
            return {}

        def get_default_policy(self):
            return {}

    parameters = {
        "Provider": "gemini",
        "AnthropicSecretArn": "arn:aws:secretsmanager:ap-northeast-2:111122223333:secret:x-AAAAAA",
        "AnthropicSecretJsonKey": "GEMINI_API_KEY",
        "ModelId": "gemini-2.5-flash",
        "PromptVersion": "p1",
        "RetentionDays": "30",
        "DownloadUrlTtlSeconds": "900",
        "DailyGenerationLimit": "200",
        "ApiRateLimit": "5",
        "ApiBurstLimit": "10",
        "LogRetentionDays": "30",
        "ExtraAllowedOrigin": "",
        "ForceModelError": "",
    }
    output = transform(template, parameters, StubPolicyLoader())
    cors = output["Resources"]["HttpApi"]["Properties"]["Body"]["x-amazon-apigateway-cors"]

    assert "allowOrigins" in cors, "CORS 블록이 비어 API에 설정되지 않는다"
    assert cors["allowOrigins"] == [{"Fn::Sub": "https://${WebDistribution.DomainName}"}]
    assert sorted(cors["allowMethods"]) == ["GET", "OPTIONS", "POST"]
    assert "authorization" in cors["allowHeaders"]


# ------------------------------------------ 대기열 · 경보 · 동적 할당 (B-1·4·5·6)


def test_the_build_queue_has_a_dead_letter_queue(resources: dict):
    """세 번까지 다시 시도하고, 그래도 안 되면 실패 보관함으로 보낸다."""
    queue = resources["BuildQueue"]["Properties"]
    assert queue["RedrivePolicy"]["maxReceiveCount"] == 3
    assert queue["RedrivePolicy"]["deadLetterTargetArn"] == {
        "Fn::GetAtt": "BuildDeadLetterQueue.Arn"
    }
    # 가시성 제한 시간은 제작 제한 시간(120초)의 6배 이상이어야 한다.
    build_timeout = resources["BuildFolderFunction"]["Properties"]["Timeout"]
    assert queue["VisibilityTimeout"] >= build_timeout * 6
    assert queue["SqsManagedSseEnabled"] is True


def test_the_build_function_scales_with_the_queue(resources: dict):
    """이용자가 늘면 대기열에 쌓인 양만큼 SQS 가 실행 수를 올린다.

    상한은 파라미터로 건다. 외부 AI 의 분당 한도를 넘지 않기 위해서다.
    """
    events = resources["BuildFolderFunction"]["Properties"]["Events"]
    build = events["Build"]["Properties"]
    assert events["Build"]["Type"] == "SQS"
    assert build["Queue"] == {"Fn::GetAtt": "BuildQueue.Arn"}
    assert build["BatchSize"] == 1
    assert build["ScalingConfig"]["MaximumConcurrency"] == {"Ref": "BuildConcurrency"}


def test_the_accept_function_no_longer_waits_for_the_ai(resources: dict):
    """접수는 짧다. 30초 제한에 닿을 이유가 없어야 한다."""
    accept = resources["GenerateFolderFunction"]["Properties"]
    assert accept["Timeout"] <= 15
    assert accept["ReservedConcurrentExecutions"] == {"Ref": "ApiFunctionConcurrency"}
    # 제작은 길어도 된다. 사용자 요청과 떨어져 있다.
    assert resources["BuildFolderFunction"]["Properties"]["Timeout"] >= 60


def test_reads_and_writes_have_separate_throttles(template: dict):
    """조회는 2~3초마다 일어난다. 제출과 한도를 나눠야 조회가 제출을 막지 않는다."""
    api = template["Resources"]["HttpApi"]["Properties"]
    assert api["DefaultRouteSettings"]["ThrottlingRateLimit"] == {"Ref": "ApiRateLimit"}
    read = api["RouteSettings"]["GET /folders/{requestId}"]
    assert read["ThrottlingRateLimit"] == {"Ref": "ApiReadRateLimit"}
    assert read["ThrottlingBurstLimit"] == {"Ref": "ApiReadBurstLimit"}
    assert template["Parameters"]["ApiReadRateLimit"]["Default"] == 30


def test_the_five_bottleneck_alarms_exist(resources: dict):
    """병목이 생겨도 팀이 모르면 소용이 없다."""
    alarms = _of_type(resources, "AWS::CloudWatch::Alarm")
    assert sorted(alarms) == [
        "ApiServerErrorAlarm",
        "DailyQuotaAlarm",
        "DeadLetterAlarm",
        "FallbackSurgeAlarm",
        "QueueBacklogAlarm",
    ]
    for name in alarms:
        properties = resources[name]["Properties"]
        assert properties["AlarmActions"] == [{"Ref": "AlarmTopic"}], name
        assert properties["TreatMissingData"] == "notBreaching", name

    backlog = resources["QueueBacklogAlarm"]["Properties"]
    assert backlog["MetricName"] == "ApproximateAgeOfOldestMessage"
    assert backlog["Threshold"] == 120
    assert resources["DailyQuotaAlarm"]["Properties"]["Threshold"] == 80


def test_the_alarm_email_is_optional(template: dict):
    """주소를 안 넣어도 알람은 만들어진다. 메일만 안 갈 뿐이다."""
    assert template["Parameters"]["AlarmEmail"]["Default"] == ""
    subscription = template["Resources"]["AlarmTopicSubscription"]
    assert subscription["Condition"] == "HasAlarmEmail"


# ------------------------------------------------- U-1 사이트가 화면을 내려준다


def test_the_site_serves_the_workspace_page_at_a_clean_path(template):
    """/workspace 는 끝에 파일 이름이 없다. S3 는 그 키를 모른다.

    CloudFront 함수로 index.html 을 붙여 주지 않으면 404 로 떨어져 첫 화면이
    대신 뜬다. 사용자가 보는 것은 "워크스페이스가 안 열린다" 이다.
    """
    resources = template["Resources"]
    function = resources["WebIndexFunction"]["Properties"]
    assert function["AutoPublish"] is True
    code = function["FunctionCode"]
    assert 'request.uri = uri + "/index.html"' in code
    assert 'uri.endsWith("/")' in code

    behavior = resources["WebDistribution"]["Properties"]["DistributionConfig"]["DefaultCacheBehavior"]
    associations = behavior["FunctionAssociations"]
    assert [a["EventType"] for a in associations] == ["viewer-request"]


def test_the_csp_allows_only_the_bridge_and_our_own_api(template):
    """U-1 4번. 화면은 사이트가 내려주고 대화는 내 PC 브릿지와만 오간다.

    connect-src 에 ws://127.0.0.1:* 가 없으면 브라우저가 그 연결을 막는다.
    반대로 아무 곳이나 열어 두면 사이트가 데이터를 밖으로 보낼 길이 생긴다.
    """
    resources = template["Resources"]
    policy = resources["WebSecurityHeaders"]["Properties"]["ResponseHeadersPolicyConfig"]
    csp = policy["SecurityHeadersConfig"]["ContentSecurityPolicy"]
    assert csp["Override"] is True

    # !Sub [문구, {변수}] 꼴이라 문구만 꺼내 본다.
    body = csp["ContentSecurityPolicy"]["Fn::Sub"]
    text = body[0] if isinstance(body, list) else body
    text = " ".join(text.split())

    assert "ws://127.0.0.1:*" in text, "브릿지로 붙을 길이 막힌다"
    assert "ws://localhost:*" in text
    # X-5: 참고 자료를 올릴 우리 S3 버킷 하나가 더해졌다. 버킷 이름까지 박아 둔다.
    assert (
        "connect-src 'self' ${ApiOrigin} ${UploadOrigin} ws://127.0.0.1:* ws://localhost:*;" in text
    )
    variables = body[1]
    assert variables["UploadOrigin"] == {
        "Fn::Sub": "https://${DataBucket}.s3.${AWS::Region}.${AWS::URLSuffix}"
    }
    # ApiOrigin 에 ${HttpApi} 를 쓰면 CloudFormation 이 배포를 거절한다.
    # WebSecurityHeaders -> HttpApi -> WebDistribution(CORS 출처) -> WebSecurityHeaders
    # 로 고리가 생긴다. 실제로 그렇게 썼다가 changeset 이 FAILED 로 떨어졌다.
    # 받은 폴더의 껍데기 페이지가 /workspace/ 를 fetch 로 받아 간다. CORS 가 없으면
    # 그 페이지가 빈 화면이 된다.
    cors = policy["CorsConfig"]
    assert cors["AccessControlAllowOrigins"]["Items"] == ["*"]
    assert cors["AccessControlAllowCredentials"] is False, "쿠키까지 열면 안 된다"
    assert cors["AccessControlAllowMethods"]["Items"] == ["GET", "HEAD", "OPTIONS"]

    api_origin = variables["ApiOrigin"]["Fn::Sub"]
    assert "${HttpApi}" not in api_origin, "순환 참조로 배포가 막힌다"
    assert api_origin == "https://*.execute-api.${AWS::Region}.${AWS::URLSuffix}"
    # 그 밖의 외부 연결은 막는다.
    assert "default-src 'none';" in text
    assert "object-src 'none';" in text
    assert "frame-ancestors 'none'" in text
    # 스크립트 쪽은 끝까지 좁게 둔다. 남의 스크립트가 우리 페이지에서 도는 것이
    # 가장 위험하다.
    assert "script-src 'self';" in text
    assert "unsafe-eval" not in text
    # 스타일만 예외다. xterm.js 가 <style> 요소를 직접 만들어 넣어, 막으면 터미널이
    # 모양 없이 나온다. 배포 뒤 콘솔에서 막힌 것을 보고 열었다.
    assert "style-src 'self' 'unsafe-inline';" in text
    assert text.count("'unsafe-inline'") == 1, "스타일 말고 다른 곳까지 열렸다"
    # 미리보기는 blob: 주소로 보여 준다.
    assert "img-src 'self' blob: data:;" in text
    assert "frame-src 'self' blob: http://127.0.0.1:*;" in text

    behavior = resources["WebDistribution"]["Properties"]["DistributionConfig"]["DefaultCacheBehavior"]
    assert behavior["ResponseHeadersPolicyId"] == {"Ref": "WebSecurityHeaders"}


def test_uploaded_references_expire_with_the_rest(resources: dict):
    """X-5: 올린 원본도 보관 기간이 지나면 지운다. 결과 ZIP 안에 사본이 있다."""
    rules = {
        rule["Id"]: rule
        for rule in resources["DataBucket"]["Properties"]["LifecycleConfiguration"]["Rules"]
    }
    uploads = rules["expire-uploads"]
    assert uploads["Status"] == "Enabled"
    assert uploads["Prefix"] == "uploads/"
    assert uploads["ExpirationInDays"] == {"Ref": "RetentionDays"}


def test_the_build_function_is_sized_for_large_references(resources: dict):
    """100MB 를 읽어 글자를 뽑고 압축한다. 메모리와 임시 디스크를 올려 둔다."""
    properties = resources["BuildFolderFunction"]["Properties"]
    assert properties["MemorySize"] >= 1536
    assert properties["EphemeralStorage"]["Size"] >= 1024


def test_the_reference_limits_are_parameters(resources: dict, template: dict):
    """한도를 코드에 박지 않는다. 배포할 때 바꿀 수 있어야 한다."""
    parameters = template["Parameters"]
    for name in ("ReferenceMaxCount", "ReferenceMaxBytes", "ReferenceTotalBytes", "UploadUrlTtlSeconds"):
        assert parameters[name]["Type"] == "Number", name
    for function in ("GenerateFolderFunction", "BuildFolderFunction"):
        env = resources[function]["Properties"]["Environment"]["Variables"]
        assert env["REFERENCE_MAX_COUNT"] == {"Ref": "ReferenceMaxCount"}, function
        assert env["REFERENCE_MAX_BYTES"] == {"Ref": "ReferenceMaxBytes"}, function
        assert env["REFERENCE_TOTAL_BYTES"] == {"Ref": "ReferenceTotalBytes"}, function


def test_the_data_bucket_takes_browser_uploads_but_never_serves_them(resources: dict):
    """X-5: 브라우저가 바로 올리므로 CORS 가 필요하다. 읽기는 열지 않는다.

    올리기를 막는 것은 출처가 아니라 서명이다. 서명은 POST /uploads 가 발급하고,
    그 API 는 우리 사이트 출처만 받는다. 그래서 CORS 는 POST 만 연다.
    """
    bucket = resources["DataBucket"]["Properties"]
    rules = bucket["CorsConfiguration"]["CorsRules"]
    assert len(rules) == 1
    assert rules[0]["AllowedMethods"] == ["POST"]
    assert "GET" not in rules[0]["AllowedMethods"]
    # 공개 접근은 그대로 막혀 있다.
    block = bucket["PublicAccessBlockConfiguration"]
    assert all(block[key] is True for key in block)
