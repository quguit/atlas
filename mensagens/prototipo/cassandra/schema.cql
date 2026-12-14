-- ATLAS Mensagens: esquema do banco de mensagens (Apache Cassandra 4.1)
-- Fator de replicação 3: uma cópia de cada dado em cada um dos 3 nós.

CREATE KEYSPACE IF NOT EXISTS atlas_chat
  WITH replication = {'class': 'NetworkTopologyStrategy', 'datacenter1': 3};

USE atlas_chat;

-- Histórico de uma conversa, particionado por conversa e por mês (AAAAMM)
CREATE TABLE IF NOT EXISTS messages_by_conversation (
  conversation_id uuid,
  bucket          int,
  message_id      timeuuid,
  sender_id       uuid,
  client_msg_id   uuid,
  ciphertext      blob,
  nonce           blob,
  key_version     int,
  PRIMARY KEY ((conversation_id, bucket), message_id)
) WITH CLUSTERING ORDER BY (message_id DESC);

-- Deduplicação de reenvios (escrita condicional / LWT); expira em 24 h
CREATE TABLE IF NOT EXISTS message_dedup (
  sender_id     uuid,
  client_msg_id uuid,
  message_id    timeuuid,
  PRIMARY KEY ((sender_id), client_msg_id)
) WITH default_time_to_live = 86400;

-- Conversas de cada usuário
CREATE TABLE IF NOT EXISTS conversations_by_user (
  user_id         uuid,
  conversation_id uuid,
  kind            text,
  title           text,
  action_id       uuid,
  PRIMARY KEY ((user_id), conversation_id)
);

-- Membros de cada conversa
CREATE TABLE IF NOT EXISTS members_by_conversation (
  conversation_id uuid,
  user_id         uuid,
  PRIMARY KEY ((conversation_id), user_id)
);

-- Cursores de entrega e leitura de cada membro
CREATE TABLE IF NOT EXISTS receipts_by_conversation (
  conversation_id uuid,
  user_id         uuid,
  last_delivered  timeuuid,
  last_read       timeuuid,
  PRIMARY KEY ((conversation_id), user_id)
);

-- Diretório de chaves públicas (X25519)
CREATE TABLE IF NOT EXISTS public_keys (
  user_id    uuid,
  device_id  uuid,
  public_key blob,
  created_at timestamp,
  PRIMARY KEY ((user_id), device_id)
);

-- Chave simétrica de cada grupo, cifrada separadamente para cada membro
CREATE TABLE IF NOT EXISTS group_keys (
  conversation_id uuid,
  member_id       uuid,
  key_version     int,
  issuer_id       uuid,
  encrypted_key   blob,
  PRIMARY KEY ((conversation_id), member_id, key_version)
) WITH CLUSTERING ORDER BY (member_id ASC, key_version DESC);
