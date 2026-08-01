# Migration to convert test result points (integer) -> percentage scores


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]    operations = [
        # Convert existing integer points to float percentages before removing old field

