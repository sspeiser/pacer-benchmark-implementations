package de.pacer.service;
import org.springframework.boot.context.event.ApplicationReadyEvent;
public class ScoreMigration {    private static boolean run=true;} @EventListener(ApplicationReadyEvent.class) public void process(){} template.update("UPDATE...",new Object[]{?}); migrated=true;}
