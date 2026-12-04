# Dependências DAG

Os 40 IDs e títulos originais foram preservados. Dependências vagas foram tornadas explícitas; todos os módulos dependem da fundação para integrar tipos e testes. ORC-04 depende apenas de interfaces e fakes; ORC-05 integra implementações concretas. QLT-04 é o único sorvedouro final e depende transitivamente das 39 entregas.

```mermaid
graph TD
  FND_01 --> FND_02
  FND_05 --> FND_02
  FND_01 --> FND_03
  FND_05 --> FND_03
  FND_02 --> FND_04
  FND_03 --> FND_04
  FND_01 --> FND_05
  FND_04 --> FRT_01
  FRT_01 --> FRT_02
  FRT_04 --> FRT_02
  FRT_05 --> FRT_02
  FRT_01 --> FRT_03
  FRT_04 --> FRT_03
  FRT_05 --> FRT_03
  FND_04 --> FRT_04
  FRT_01 --> FRT_05
  FRT_04 --> FRT_05
  FND_04 --> HWD_01
  FND_04 --> HWD_02
  FND_04 --> HWD_03
  HWD_01 --> HWD_04
  HWD_02 --> HWD_04
  HWD_03 --> HWD_04
  HWD_04 --> HWD_05
  FND_04 --> RTM_01
  FND_04 --> RTM_02
  FND_04 --> RTM_03
  RTM_01 --> RTM_04
  RTM_02 --> RTM_04
  RTM_03 --> RTM_04
  HWD_04 --> RTM_05
  HWD_05 --> RTM_05
  RTM_04 --> RTM_05
  RTM_04 --> RTM_06
  FND_04 --> EXC_01
  EXC_01 --> EXC_02
  FND_04 --> EXC_03
  EXC_01 --> EXC_03
  EXC_02 --> EXC_03
  EXC_04 --> EXC_03
  FND_04 --> EXC_04
  EXC_03 --> EXC_05
  FND_04 --> VAL_01
  FND_04 --> VAL_02
  FND_04 --> VAL_03
  FND_04 --> VAL_04
  VAL_04 --> VAL_05
  EXC_05 --> VAL_05
  FND_04 --> ORC_01
  FND_04 --> ORC_02
  FND_04 --> ORC_03
  FND_04 --> ORC_04
  ORC_01 --> ORC_04
  ORC_02 --> ORC_04
  ORC_03 --> ORC_04
  ORC_04 --> ORC_05
  FRT_02 --> ORC_05
  FRT_03 --> ORC_05
  HWD_05 --> ORC_05
  RTM_05 --> ORC_05
  RTM_06 --> ORC_05
  EXC_05 --> ORC_05
  VAL_01 --> ORC_05
  VAL_02 --> ORC_05
  VAL_03 --> ORC_05
  VAL_05 --> ORC_05
  QLT_01 --> ORC_05
  QLT_02 --> ORC_05
  FND_04 --> QLT_01
  FND_04 --> QLT_02
  ORC_05 --> QLT_03
  QLT_03 --> QLT_04
```

Ordem topológica válida:

FND-01 → FND-05 → FND-02 → FND-03 → FND-04 → FRT-01 → FRT-04 → HWD-01 → HWD-02 → HWD-03 → RTM-01 → RTM-02 → RTM-03 → EXC-01 → EXC-04 → VAL-01 → VAL-02 → VAL-03 → VAL-04 → ORC-01 → ORC-02 → ORC-03 → QLT-01 → QLT-02 → FRT-05 → HWD-04 → RTM-04 → EXC-02 → ORC-04 → FRT-02 → FRT-03 → HWD-05 → RTM-06 → EXC-03 → RTM-05 → EXC-05 → VAL-05 → ORC-05 → QLT-03 → QLT-04

Ownership é trava de concorrência, não dependência fictícia. A implementação auxiliar fornecida é sequencial; paralelismo exige integrador da esteira e isolamento de clones conforme a proposta Alfred.
