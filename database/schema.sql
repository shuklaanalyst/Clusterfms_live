-- --------------------------------------------------------
-- Smart City RWA Facility Management System DDL Schema
-- Compatible with MySQL and TiDB Cloud (Port 4000)
-- --------------------------------------------------------

SET FOREIGN_KEY_CHECKS = 0;

-- 1. Users Table
DROP TABLE IF EXISTS `users`;
CREATE TABLE `users` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `username` VARCHAR(100) NOT NULL UNIQUE,
    `password_hash` VARCHAR(120) NOT NULL,
    `role` VARCHAR(30) NOT NULL,
    `email` VARCHAR(120) NOT NULL UNIQUE,
    `status` VARCHAR(20) DEFAULT 'Active',
    `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
    INDEX `idx_username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 2. Clusters Table
DROP TABLE IF EXISTS `clusters`;
CREATE TABLE `clusters` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `name` VARCHAR(100) NOT NULL UNIQUE,
    `description` TEXT,
    `status` VARCHAR(20) DEFAULT 'Active',
    INDEX `idx_cluster_name` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 3. Towers Table
DROP TABLE IF EXISTS `towers`;
CREATE TABLE `towers` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `name` VARCHAR(100) NOT NULL,
    `cluster_id` INT NOT NULL,
    `floors_count` INT NOT NULL DEFAULT 1,
    `status` VARCHAR(20) DEFAULT 'Active',
    CONSTRAINT `fk_towers_cluster` FOREIGN KEY (`cluster_id`) REFERENCES `clusters` (`id`) ON DELETE CASCADE,
    INDEX `idx_tower_name` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 4. Flats Table
DROP TABLE IF EXISTS `flats`;
CREATE TABLE `flats` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `flat_number` VARCHAR(20) NOT NULL,
    `flat_type` VARCHAR(30) NOT NULL,
    `area` float,
    `owner_name` VARCHAR(100) NOT NULL,
    `status` VARCHAR(30) DEFAULT 'Vacant',
    `tower_id` INT NOT NULL,
    `cluster_id` INT NOT NULL,
    CONSTRAINT `fk_flats_tower` FOREIGN KEY (`tower_id`) REFERENCES `towers` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_flats_cluster` FOREIGN KEY (`cluster_id`) REFERENCES `clusters` (`id`) ON DELETE CASCADE,
    INDEX `idx_flat_number` (`flat_number`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 5. Residents Table
DROP TABLE IF EXISTS `residents`;
CREATE TABLE `residents` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `name` VARCHAR(100) NOT NULL,
    `user_id` INT NULL,
    `cluster_id` INT NOT NULL,
    `tower_id` INT NOT NULL,
    `flat_id` INT NOT NULL,
    `type` VARCHAR(20) NOT NULL,
    `mobile` VARCHAR(20) NOT NULL,
    `email` VARCHAR(100) NOT NULL,
    `family_members` TEXT,
    `vehicle_details` TEXT,
    `emergency_contact` VARCHAR(150),
    `profile_photo` VARCHAR(255),
    `status` VARCHAR(20) DEFAULT 'Active',
    CONSTRAINT `fk_residents_user` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE SET NULL,
    CONSTRAINT `fk_residents_cluster` FOREIGN KEY (`cluster_id`) REFERENCES `clusters` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_residents_tower` FOREIGN KEY (`tower_id`) REFERENCES `towers` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_residents_flat` FOREIGN KEY (`flat_id`) REFERENCES `flats` (`id`) ON DELETE CASCADE,
    INDEX `idx_resident_name` (`name`),
    INDEX `idx_resident_mobile` (`mobile`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 6. Facilities Table
DROP TABLE IF EXISTS `facilities`;
CREATE TABLE `facilities` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `name` VARCHAR(100) NOT NULL UNIQUE,
    `code` VARCHAR(30) NOT NULL UNIQUE,
    `capacity` INT NOT NULL,
    `booking_rules` TEXT,
    `opening_hour` TIME NOT NULL,
    `closing_hour` TIME NOT NULL,
    `slot_duration_mins` INT DEFAULT 60,
    `maintenance_schedule` TEXT,
    `status` VARCHAR(20) DEFAULT 'Active',
    INDEX `idx_facility_name` (`name`),
    INDEX `idx_facility_code` (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 7. Bookings Table
DROP TABLE IF EXISTS `bookings`;
CREATE TABLE `bookings` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `facility_id` INT NOT NULL,
    `resident_id` INT NOT NULL,
    `cluster_id` INT NOT NULL,
    `tower_id` INT NOT NULL,
    `flat_id` INT NOT NULL,
    `event_name` VARCHAR(150) NOT NULL,
    `booking_date` DATE NOT NULL,
    `start_time` TIME NOT NULL,
    `end_time` TIME NOT NULL,
    `guests_count` INT DEFAULT 0,
    `status` VARCHAR(30) DEFAULT 'Pending',
    `payment_status` VARCHAR(30) DEFAULT 'Unpaid',
    `remarks` TEXT,
    `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT `fk_bookings_facility` FOREIGN KEY (`facility_id`) REFERENCES `facilities` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_bookings_resident` FOREIGN KEY (`resident_id`) REFERENCES `residents` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_bookings_cluster` FOREIGN KEY (`cluster_id`) REFERENCES `clusters` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_bookings_tower` FOREIGN KEY (`tower_id`) REFERENCES `towers` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_bookings_flat` FOREIGN KEY (`flat_id`) REFERENCES `flats` (`id`) ON DELETE CASCADE,
    INDEX `idx_booking_date` (`booking_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 8. Attendances Table
DROP TABLE IF EXISTS `attendances`;
CREATE TABLE `attendances` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `facility_id` INT NOT NULL,
    `resident_id` INT NOT NULL,
    `cluster_id` INT NOT NULL,
    `tower_id` INT NOT NULL,
    `flat_id` INT NOT NULL,
    `date` DATE NOT NULL,
    `check_in` TIME NOT NULL,
    `check_out` TIME,
    `duration_mins` INT,
    CONSTRAINT `fk_attendances_facility` FOREIGN KEY (`facility_id`) REFERENCES `facilities` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_attendances_resident` FOREIGN KEY (`resident_id`) REFERENCES `residents` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_attendances_cluster` FOREIGN KEY (`cluster_id`) REFERENCES `clusters` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_attendances_tower` FOREIGN KEY (`tower_id`) REFERENCES `towers` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_attendances_flat` FOREIGN KEY (`flat_id`) REFERENCES `flats` (`id`) ON DELETE CASCADE,
    INDEX `idx_attendance_date` (`date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 10. Notices Table
DROP TABLE IF EXISTS `notices`;
CREATE TABLE `notices` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `title` VARCHAR(150) NOT NULL,
    `content` TEXT NOT NULL,
    `target_role` VARCHAR(50) DEFAULT 'All',
    `created_by` INT NOT NULL,
    `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT `fk_notices_creator` FOREIGN KEY (`created_by`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 11. Audit Logs Table
DROP TABLE IF EXISTS `audit_logs`;
CREATE TABLE `audit_logs` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `user_id` INT NULL,
    `username` VARCHAR(80) NOT NULL,
    `action` VARCHAR(255) NOT NULL,
    `ip_address` VARCHAR(45),
    `timestamp` DATETIME DEFAULT CURRENT_TIMESTAMP,
    `details` TEXT,
    CONSTRAINT `fk_audit_user` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 12. QR Codes Table
DROP TABLE IF EXISTS `qr_codes`;
CREATE TABLE `qr_codes` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `facility_id` INT NOT NULL,
    `qr_token` VARCHAR(100) NOT NULL UNIQUE,
    `status` VARCHAR(20) DEFAULT 'Active',
    `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
    `updated_at` DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    `created_by` INT NULL,
    `updated_by` INT NULL,
    `is_active` BOOLEAN DEFAULT TRUE,
    `deleted_at` DATETIME NULL,
    CONSTRAINT `fk_qr_codes_facility` FOREIGN KEY (`facility_id`) REFERENCES `facilities` (`id`) ON DELETE CASCADE,
    INDEX `idx_qr_token` (`qr_token`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

SET FOREIGN_KEY_CHECKS = 1;
