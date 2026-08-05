package de.pacer.domain;

import jakarta.persistence.*;

@Entity
@Table(name = "migration_log")
public class MigrationLog {

    @Id
    private String migrationName;

    public MigrationLog() {}

    public MigrationLog(String migrationName) {
        this.migrationName = migrationName;
    }

    public String getMigrationName() { return migrationName; }
    public void setMigrationName(String migrationName) { this.migrationName = migrationName; }
}
