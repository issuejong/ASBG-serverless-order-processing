# ASBG Serverless Order Processing

AWS Step Functions와 EventBridge를 중심으로 주문 성공과 장애 복구를 시연하는 서버리스 주문 처리 시스템입니다.

## 시연할 흐름

```text
POST /orders
  -> 주문 검증
  -> 재고 조건부 차감
  -> 가상 결제
  -> 주문 완료 또는 재고 복구
  -> EventBridge 이벤트 발행
  -> SQS 배송 처리와 SNS 이메일 알림
```

다음 네 가지 상황을 시연합니다.

1. 정상 주문: 주문 완료, 재고 감소, 배송 요청, 이메일 알림
2. 재고 부족: 결제 전 주문 실패
3. 결제 실패: 재고를 다시 복구하는 Saga 보상 처리
4. 배송 실패: SQS 재시도 후 DLQ 이동

## 사용 기술

- Python 3.13, AWS Lambda
- AWS SAM / CloudFormation
- API Gateway HTTP API
- DynamoDB
- Step Functions Standard Workflow
- EventBridge, SQS, SNS
- 표준 라이브러리 `unittest`

## 폴더 구성

- `template.yaml`: 모든 AWS 인프라 정의
- `src/`: Lambda 함수 코드
- `statemachine/`: 주문 워크플로 정의
- `tests/`: 단위 테스트
- `events/`: 예시 주문 요청
- `scripts/`: 데이터 초기화와 발표용 시연 스크립트

## 배포 전 확인

AWS 계정에 자원을 만들기 전, 다음 명령이 성공해야 합니다.

```bash
sam --version
aws login --profile asbg-root
aws sts get-caller-identity --profile asbg-root
```

Root Access Key나 비밀번호는 파일에 저장하지 않습니다.

## 로컬 검사

```bash
sam validate --lint
sam build
python3 -m unittest discover -s tests -v
```

## AWS 배포

```bash
sam deploy --guided --profile asbg-root
```

배포 과정에서 다음 값을 사용합니다.

- Stack name: `serverless-order-demo-dev`
- Region: `ap-northeast-2`
- Stage: `dev`
- NotificationEmail: 실제 확인 가능한 본인 이메일

배포 직후 SNS에서 보내는 이메일의 **Confirm subscription** 버튼을 눌러야 알림을 받을 수 있습니다.

## 발표 후 삭제

```bash
sam delete --stack-name serverless-order-demo-dev --region ap-northeast-2 --profile asbg-root
aws logout --profile asbg-root
```
