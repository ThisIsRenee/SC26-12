CREATE DATABASE IF NOT EXISTS financial_report_assistant
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'fra_app'@'localhost' IDENTIFIED BY 'change_this_password';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX
  ON financial_report_assistant.* TO 'fra_app'@'localhost';
FLUSH PRIVILEGES;
